"""Whether a bolted joint slips, separates or overloads its bolts, in closed form
(`simulate("bolts")`, docs/sim/bolts.md). The honest alternative to treating a
bolted joint as welded.

No FreeCAD in this file, like `structural.py`: `mechanics.bolts` reads the screws
and materials out of the design and this does the arithmetic. Every number is the
caller's with its source; none is stored or looked up, and a missing one makes
only what needs it NOT MEASURED, naming it.

THE MODEL. The clamped parts are rigid and every bolt is parallel to `axis`, the
direction the LOADED part moves to leave the fixed one. About the bolt group's
centroid C, in the interface plane:

    F_n = F . n                        force opening the joint (+)
    F_s = F - F_n n                    force in the interface plane
    M   = moment + (at - C) x F        N*mm
    shear on bolt i      V_i = F_s / N + (M . n / J) (n x r_i),   J = sum |r_i|^2
    external tension     T_i = F_n / N + g . r_i,   (sum r r^T) g = n x M_in_plane
    clamp left           P - (1 - C) T_i
    bolt load            max(P + C T_i, T_i)        (T_i alone once it has opened)
    slip margin          mu * interfaces * clamp left / |V_i|
    separation margin    P / ((1 - C) T_i)

C is the share of an external tension the bolt takes (0 to 1). Not stated, it is
not invented: every figure is given between its two bounds.

Units: mm, N, N*mm (a tightening torque is N*m), MPa.
"""
import math

from . import structural
from .stress_inputs import OWN_ESTIMATE, NotMeasured, stated

#: Material keys (`ops.MATERIALS`) that are plastics, whose preload relaxes by
#: creep. Which materials they are, not a figure about any of them.
PLASTICS = ("pla", "petg", "abs", "asa", "nylon", "tpu", "resin", "polycarbonate",
            "polypropylene", "acrylic")
#: Bolt axes farther apart than this (degrees) are not one joint of this model.
PARALLEL_DEG = 0.5
#: Positions farther apart than this along the axis are not one interface plane.
PLANE_MM = 0.1

ASSUMPTIONS = (
    "closed form: the clamped parts are rigid and the bolts parallel; the load is shared "
    "as an elastic bolt group about the centroid of the bolts (equal bolt stiffness)",
    "`axis` is the direction the loaded part moves to open the joint; a tension is positive "
    "along it",
    "an overturning moment is carried by the bolts alone about their centroid, not about an "
    "edge of the contact face; PRYING is not included and can raise the bolt tension",
    "slip is judged bolt by bolt (the bolt with the least clamp against its own shear), "
    "which is at or below the load at which the whole joint moves",
    "no hole clearance, bolt bending or bearing on the plate is checked",
)
NOT_MODELLED = ("Not modelled: prying, embedding and preload loss, fatigue, thread stripping.")


# ── reading the arguments ───────────────────────────────────────────────────

def _figure(value, source, fallback, name, unit, zero=False):
    """(number, tag, text), None when not given; NotMeasured when unusable."""
    if value is None:
        return None
    if zero and not isinstance(value, bool) and value in (0, 0.0):
        _, tag, text = stated(1, source or fallback, name, unit)
        return 0.0, tag, text
    return stated(value, source or fallback, name, unit)


def _vector(value, source, fallback, name, unit):
    """([x, y, z], tag, text) or None."""
    if value is None:
        return None
    v = structural.point(value, name)
    _, tag, text = stated(1, source or fallback, name, unit)
    return v, tag, text


def _unit_vector(value, name):
    v = structural.point(value, name)
    size = math.sqrt(structural.dot(v, v))
    if size < 1e-12:
        raise ValueError(f"`{name}` must be a direction, not [0, 0, 0]")
    return tuple(c / size for c in v)


def _add(a, b, k=1.0):
    return tuple(a[i] + k * b[i] for i in range(3))


def _norm(a):
    return math.sqrt(structural.dot(a, a))


def _basis(n):
    seed = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = _add(seed, n, -structural.dot(seed, n))
    e1 = tuple(c / _norm(e1) for c in e1)
    return e1, structural.cross(n, e1)


def _group_solve(rs, e1, e2, s):
    """g in the plane with (sum r r^T) g = s, or None when the pattern cannot
    carry *s* (one bolt, or bolts in a line with the moment about that line)."""
    uv = [(structural.dot(r, e1), structural.dot(r, e2)) for r in rs]
    a = sum(u * u for u, _ in uv)
    b = sum(u * v for u, v in uv)
    c = sum(v * v for _, v in uv)
    s1, s2 = structural.dot(s, e1), structural.dot(s, e2)
    size = math.hypot(s1, s2)
    if size < 1e-6:
        return (0.0, 0.0, 0.0)
    half = math.hypot((a - c) / 2.0, b)
    theta = 0.5 * math.atan2(2 * b, a - c)
    g1 = g2 = 0.0
    top = (a + c) / 2.0 + half
    for value, (x, y) in ((top, (math.cos(theta), math.sin(theta))),
                          ((a + c) / 2.0 - half, (-math.sin(theta), math.cos(theta)))):
        part = s1 * x + s2 * y
        if value <= max(1e-9 * top, 1e-9):
            if abs(part) > 1e-6 * size:
                return None
            continue
        g1 += part / value * x
        g2 += part / value * y
    return _add(tuple(g1 * k for k in e1), e2, g2)


def _low(values):
    """The smallest of margins, where None is unlimited."""
    finite = [v for v in values if v is not None]
    return min(finite) if finite else None


def _fmt(v):
    return "unlimited" if v is None else f"{v:.3g}"


def _span(lo, hi, same):
    if same or (lo is not None and hi is not None and abs(hi - lo) < 1e-9):
        return _fmt(lo)
    return f"{_fmt(lo)} to {_fmt(hi)}"


def _status(lo, hi):
    if lo is None or lo >= 1.0 - 1e-9:
        return "holds"
    if hi is not None and hi < 1.0 - 1e-9:
        return "fails"
    return "depends on C"


def _not_measured(reasons, **extra):
    return {"measured": False, "status": "NOT MEASURED", "reasons": reasons, "ok": None,
            "summary": "NOT MEASURED: " + "; ".join(reasons),
            "assumptions": list(ASSUMPTIONS), **extra}


# ── the analysis ────────────────────────────────────────────────────────────

def analyse(bolts, axis=None, interface_at=None, preload_n=None, preload_source=None,
            torque_nm=None, torque_source=None, nut_factor=None, nut_factor_source=None,
            d_mm=None, d_source=None, mu=None, mu_source=None, interfaces=1, force_n=None,
            force_source=None, at=None, moment_nmm=None, moment_source=None,
            stress_area_mm2=None, stress_area_source=None, proof_n=None, proof_mpa=None,
            proof_source=None, yield_mpa=None, yield_source=None, C=None, C_source=None,
            source=None, counted=False, plastics=(), notes=()):
    """*bolts* is [{name, position: (x, y, z) or None, d_mm, d_text}]. With
    *counted* only the number of bolts is known. *plastics* are (body, material)
    of clamped plastic bodies; *notes* are sentences about how the bolts were read."""
    number = len(bolts)
    if preload_n is not None and torque_nm is not None:
        raise ValueError("give `preload_n` or `torque_nm` with `nut_factor`, not both")
    if isinstance(interfaces, bool) or not isinstance(interfaces, int) or interfaces < 1:
        raise ValueError("`interfaces` is how many faces slip: a whole number, 1 or more")
    if C is not None and not (not isinstance(C, bool) and isinstance(C, (int, float))
                              and 0 <= C <= 1):
        raise ValueError("`C` is the bolt's share of an external tension: a number from 0 to 1")
    at = None if at is None else structural.point(at, "at")
    interface_at = None if interface_at is None else structural.point(interface_at,
                                                                     "interface_at")
    reasons, figures = [], {}

    def take(name, getter):
        try:
            got = getter()
        except NotMeasured as exc:
            reasons.append(exc.args[0])
            return None
        if got is not None:
            figures[name] = got
        return got

    P0 = take("preload_n", lambda: _figure(preload_n, preload_source, source,
                                           "preload_n", "N"))
    torque = take("torque_nm", lambda: _figure(torque_nm, torque_source, source,
                                               "torque_nm", "N*m"))
    factor = take("nut_factor", lambda: _figure(nut_factor, nut_factor_source, source,
                                                "nut_factor", "a ratio"))
    dia = take("d_mm", lambda: _figure(d_mm, d_source, source, "d_mm", "mm"))
    friction = take("mu", lambda: _figure(mu, mu_source, source, "mu", "a ratio"))
    share = take("C", lambda: _figure(C, C_source, source, "C", "a ratio", zero=True))
    area = take("stress_area_mm2", lambda: _figure(stress_area_mm2, stress_area_source,
                                                   source, "stress_area_mm2", "mm2"))
    proof = take("proof_n", lambda: _figure(proof_n, proof_source, source, "proof_n", "N"))
    proof_s = take("proof_mpa", lambda: _figure(proof_mpa, proof_source, source,
                                                "proof_mpa", "MPa"))
    yld = take("yield_mpa", lambda: _figure(yield_mpa, yield_source, source,
                                            "yield_mpa", "MPa"))
    force = take("force_n", lambda: _vector(force_n, force_source, source, "force_n", "N"))
    moment = take("moment_nmm", lambda: _vector(moment_nmm, moment_source, source,
                                                "moment_nmm", "N*mm"))

    # preload, per bolt (screws of different sizes get different ones from a torque)
    preload, how = [None] * number, None
    if P0 is not None:
        preload = [P0[0]] * number
        how = f"preload {P0[0]:g} N per bolt [{P0[2]}]"
    elif torque_nm is not None:
        sizes = [dia[0] if dia else b.get("d_mm") for b in bolts]
        if factor is None:
            reasons.append("the preload from `torque_nm` needs `nut_factor`")
        if any(s is None for s in sizes):
            reasons.append("the preload from `torque_nm` needs `d_mm`, the bolt's nominal "
                           "diameter")
        if torque is not None and factor is not None and all(s is not None for s in sizes):
            preload = [torque[0] * 1000.0 / (factor[0] * s) for s in sizes]
            said = ", ".join(sorted({f"{p:.0f} N (d {s:g} mm)" for p, s in zip(preload, sizes)}))
            how = (f"preload F = T / (K d) = {torque[0]:g} N*m / ({factor[0]:g} x d) = {said} "
                   f"per bolt [torque: {torque[2]}; nut factor: {factor[2]}]")
    elif preload_n is None:
        reasons.append("the preload: give `preload_n`, or `torque_nm` with `nut_factor`")

    # the geometry and the loads each bolt takes
    shear, tension, load_reasons = None, None, []
    n = None
    if axis is None:
        load_reasons.append("`axis`, the direction the loaded part moves to open the joint")
    else:
        n = _unit_vector(axis, "axis")
    if force_n is None and moment_nmm is None:
        load_reasons.append("the load: give `force_n` with `at`, and/or `moment_nmm`")
    if force_n is not None and force is None:
        load_reasons.append("a usable `force_n`")
    if force is not None and at is None and not counted:
        load_reasons.append("`at`, the point the force acts at")
    if counted and at is not None:
        load_reasons.append("`positions`: with only a `count` the lever from `at` to the "
                            "bolts is not known")
    centre = None
    if n is not None and not load_reasons:
        points = [(0.0, 0.0, 0.0) if counted else b["position"] for b in bolts]
        centre = tuple(sum(p[i] for p in points) / number for i in range(3))
        F = force[0] if force else (0.0, 0.0, 0.0)
        F_n = structural.dot(F, n)
        F_s = _add(F, n, -F_n)
        planar_needed = False
        if interface_at is not None:
            centre = _add(centre, n, structural.dot(_add(interface_at, centre, -1.0), n))
        elif _norm(F_s) > 1e-9 and not counted:
            heights = [structural.dot(p, n) for p in points]
            if any(b.get("body") for b in bolts) or max(heights) - min(heights) > PLANE_MM:
                load_reasons.append(
                    "`interface_at`, a point on the face that would slip: the force in that "
                    "plane overturns the joint by its height above it, which the bolts' "
                    "own positions do not say")
                planar_needed = True
        if not planar_needed:
            M = moment[0] if moment else (0.0, 0.0, 0.0)
            if force and not counted:
                M = _add(M, structural.cross(_add(at, centre, -1.0), F))
            rs = []
            for p in points:
                r = _add(p, centre, -1.0)
                rs.append(_add(r, n, -structural.dot(r, n)))
            M_t = structural.dot(M, n)
            M_o = _add(M, n, -M_t)
            J = sum(structural.dot(r, r) for r in rs)
            if J > 1e-9:
                shear = [_add(tuple(c / number for c in F_s), structural.cross(n, r), M_t / J)
                         for r in rs]
            elif abs(M_t) < 1e-6:
                shear = [tuple(c / number for c in F_s)] * number
            else:
                load_reasons.append(
                    f"the shear: {M_t:.4g} N*mm twists the joint about the bolts' axis and "
                    + ("with only a `count` the bolts' positions are not known"
                       if counted else
                       "one point of bolts cannot resist it by shear (the friction torque of "
                       "a clamp face is not modelled)"))
            e1, e2 = _basis(n)
            g = _group_solve(rs, e1, e2, structural.cross(n, M_o))
            if g is None:
                load_reasons.append(
                    f"the tension in each bolt: the bolt pattern cannot carry the "
                    f"{_norm(M_o):.4g} N*mm overturning moment (one bolt, bolts in a line "
                    f"with the moment about that line, or only a `count`); the faces "
                    f"carry it and they are not modelled")
            else:
                tension = [F_n / number + structural.dot(g, r) for r in rs]
    reasons += load_reasons
    if shear is None and tension is None:
        return _not_measured(reasons, preload_n=preload[0] if preload else None,
                             bolts_read=[b["name"] for b in bolts], preload_from=how)

    names, warnings = [b["name"] for b in bolts], list(notes)
    c = None if share is None else share[0]
    checks, rows = {}, [{"bolt": name} for name in names]
    for i, row in enumerate(rows):
        if bolts[i].get("position") is not None:
            row["position_mm"] = [round(v, 4) for v in bolts[i]["position"]]
        if shear is not None:
            row["shear_n"] = round(_norm(shear[i]), 4)
        if tension is not None:
            row["external_tension_n"] = round(tension[i], 4)
        row["preload_n"] = None if preload[i] is None else round(preload[i], 4)

    def bounds(P, T):
        """(clamp left lo, hi), (bolt load lo, hi) over C, or at the stated C."""
        values = [c] if c is not None else [0.0, 1.0]
        clamp = [P - (1 - k) * T for k in values]
        load = [max(P + k * T, T, 0.0) for k in values]
        return (min(clamp), max(clamp)), (min(load), max(load))

    have_pre = all(p is not None for p in preload)
    need_pre = "the preload"
    # separation
    if tension is None:
        checks["separation"] = {"status": "NOT MEASURED", "needs": "each bolt's tension"}
    elif not have_pre:
        checks["separation"] = {"status": "NOT MEASURED", "needs": need_pre}
    else:
        margins = []
        for i, T in enumerate(tension):
            (clamp_lo, clamp_hi), _ = bounds(preload[i], T)
            rows[i]["clamp_left_n"] = [round(clamp_lo, 4), round(clamp_hi, 4)]
            if T <= 1e-9:
                lo = hi = None
            elif c is None:
                lo, hi = preload[i] / T, None
            else:
                lo = hi = None if c >= 1 else preload[i] / ((1 - c) * T)
            rows[i]["separation_margin"] = lo if lo is None else round(lo, 4)
            margins.append((lo, hi, i))
        checks["separation"] = _governing(margins, names)
    # slip
    if shear is None:
        checks["slip"] = {"status": "NOT MEASURED", "needs": "each bolt's shear"}
    elif max(_norm(v) for v in shear) <= 1e-9:
        checks["slip"] = {"status": "holds", "margin": None, "margin_high": None,
                          "bolt": None, "note": "no force in the interface plane"}
    elif friction is None or not have_pre or tension is None:
        missing = [w for w, gone in (("`mu`", friction is None), (need_pre, not have_pre),
                                     ("each bolt's tension", tension is None)) if gone]
        checks["slip"] = {"status": "NOT MEASURED", "needs": ", ".join(missing)}
    else:
        margins = []
        for i, v in enumerate(shear):
            V = _norm(v)
            (clamp_lo, clamp_hi), _ = bounds(preload[i], tension[i])
            if V <= 1e-9:
                lo = hi = None
            else:
                lo, hi = (friction[0] * interfaces * max(0.0, k) / V
                          for k in (clamp_lo, clamp_hi))
            rows[i]["slip_margin"] = lo if lo is None else round(lo, 4)
            margins.append((lo, hi, i))
        checks["slip"] = _governing(margins, names)
    # bolt load against proof (or yield)
    limits = None
    if proof is not None:
        limits, against = proof[0], f"proof load {proof[0]:g} N [{proof[2]}]"
    elif (proof_s or yld) and area:
        stress, kind = (proof_s, "proof") if proof_s else (yld, "yield")
        limits = stress[0] * area[0]
        against = (f"{kind} load {stress[0]:g} MPa x {area[0]:g} mm2 = {limits:.5g} N "
                   f"[strength: {stress[2]}; area: {area[2]}]")
    if tension is not None and have_pre:
        margins = []
        for i, T in enumerate(tension):
            _, (load_lo, load_hi) = bounds(preload[i], T)
            rows[i]["bolt_load_n"] = [round(load_lo, 4), round(load_hi, 4)]
            if limits is not None:
                lo = limits / load_hi if load_hi > 0 else None
                hi = limits / load_lo if load_lo > 0 else None
                rows[i]["load_margin"] = lo if lo is None else round(lo, 4)
                margins.append((lo, hi, i))
    if tension is None or not have_pre:
        checks["bolt_load"] = {"status": "NOT MEASURED",
                               "needs": need_pre if tension is not None
                               else "each bolt's tension"}
    elif limits is None:
        needs = ("`stress_area_mm2`" if (proof_s or yld) else
                 "`proof_n`, or `proof_mpa` (or `yield_mpa`) with `stress_area_mm2`")
        checks["bolt_load"] = {"status": "NOT MEASURED", "needs": needs}
    else:
        checks["bolt_load"] = _governing(margins, names)
        checks["bolt_load"]["against"] = against

    for body, material in plastics:
        warnings.append(
            f"{body} is {material}, a plastic: it creeps under the clamp, so the preload "
            f"relaxes with time and temperature and these margins are those of the preload "
            f"as stated, not of the preload later (no factor is assumed)")

    guessed = [k for k, f in figures.items() if f[1] == "guess"]
    own = None
    if guessed:
        said = ", ".join(
            f"{k} " + (f"{figures[k][0]:g}" if not isinstance(figures[k][0], tuple)
                       else "[" + ", ".join(f"{v:g}" for v in figures[k][0]) + "]")
            for k in guessed)
        own = f"{OWN_ESTIMATE} (source `guess`), used as given: {said}"
    measured = {k: v for k, v in checks.items() if v["status"] != "NOT MEASURED"}
    ranked = sorted((v["margin"], k) for k, v in measured.items() if v.get("margin") is not None)
    unmeasured = [k for k, v in checks.items() if v["status"] == "NOT MEASURED"]
    ok = None
    if any(v["status"] == "fails" for v in checks.values()):
        ok = False
    elif all(checks[k]["status"] == "holds" for k in ("slip", "separation")) and (
            checks["bolt_load"]["status"] == "holds"
            or (checks["bolt_load"]["status"] == "NOT MEASURED"
                and not (proof or proof_s or yld))):
        ok = True

    words = {"slip": "slip", "separation": "separation", "bolt_load": "bolt overload"}
    head = []
    if ranked:
        margin, key = ranked[0]
        head.append(f"closest to its limit: {words[key]}, margin {margin:.3g} (capacity / demand) "
                    f"at {checks[key]['bolt']}"
                    + (f", among what was measured ({', '.join(words[k] for k in unmeasured)} "
                       f"was not)" if unmeasured else ""))
    elif measured:
        head.append("no load asks anything of what was measured")
    for key, check in checks.items():
        label = words[key]
        if check["status"] == "NOT MEASURED":
            head.append(f"{label} NOT MEASURED: needs {check['needs']}")
            continue
        if check.get("margin") is None:
            head.append(f"{label}: " + (check.get("note") or
                        ("no bolt is pulled" if key == "separation" else "nothing is asked")))
            continue
        span = _span(check["margin"], check["margin_high"], c is not None)
        verdict = {"holds": "holds", "fails": "FAILS",
                   "depends on C": "NOT DECIDED, it depends on C"}[check["status"]]
        head.append(f"{label}: {verdict}, margin {span} at {check['bolt']}"
                    + (f" against {check['against']}" if "against" in check else ""))
    if c is None and tension is not None and any(abs(T) > 1e-9 for T in tension):
        head.append("C (the bolt's share of an external tension) was not given, so margins "
                    "run between C = 0 (worst for slip and separation) and C = 1 (worst for "
                    "the bolt's load); the figure quoted first is the worst bound")
    if how:
        head.append(how)
    if friction is not None and shear is not None:
        head.append(f"friction {friction[0]:g} [{friction[2]}] on {interfaces} interface(s)")
    if checks["slip"]["status"] != "holds" and shear is not None:
        worst = max(range(number), key=lambda i: _norm(shear[i]))
        V = _norm(shear[worst])
        said = (f"if it slips, the bolt carries the shear itself: {V:.4g} N at {names[worst]}"
                f", {V / interfaces:.4g} N per shear plane")
        if area is not None:
            said += (f", {V / interfaces / area[0]:.4g} MPa on the stress area (thread in the "
                     f"plane, planes sharing equally; bearing on the plates is not checked)")
        head.append(said)
    if force is not None and not counted and interface_at is None \
            and tension is not None:
        head.append("the interface plane was taken as the plane of the bolt positions")
    if counted:
        head.append("only a `count` was given: the force is taken to act through the centre "
                    "of the bolts in the interface, so nothing overturns or twists the joint; "
                    "give `positions` and `at` if it does not")
    head += [f"NOT MEASURED: {r}" for r in reasons]
    if own:
        head.append(own)
    head += [w for w in warnings]
    head.append(NOT_MODELLED)
    return {"measured": True, "ok": ok, "checks": checks, "bolts": rows,
            "governs": ranked[0][1] if ranked else None,
            "centroid_mm": None if counted else [round(v, 4) for v in centre],
            "axis": [round(v, 6) for v in n], "C": c, "interfaces": interfaces,
            "preload_from": how, "guessed": guessed, "warnings": warnings, "reasons": reasons,
            "assumptions": list(ASSUMPTIONS),
            "summary": ". ".join(s[0].upper() + s[1:] for s in head if s)}


def _governing(margins, names):
    """One check's answer from (lo, hi, bolt index) rows: the worst bolt."""
    lo = _low([m[0] for m in margins])
    hi = _low([m[1] for m in margins])
    worst = None
    for m in margins:
        if m[0] is not None and m[0] == lo:
            worst = names[m[2]]
            break
    return {"status": _status(lo, hi),
            "margin": None if lo is None else round(lo, 4),
            "margin_high": None if hi is None else round(hi, 4), "bolt": worst}
