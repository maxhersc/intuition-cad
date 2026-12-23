"""What a printed part's LAYERS do to its stiffness and strength (docs/sim/layers.md).

No FreeCAD here, so the rules and the arithmetic run and are tested on any machine
(`tests/test_layers.py`). `layer_checks.py` is the part that reads the kernel: the stress
field of a solve, the layer at a point, the side the print-ready export would put down.

THE MATERIAL is transversely isotropic: `E_gpa` in every direction within a layer,
`E_across_gpa` along the BUILD DIRECTION (the bed's normal, the way the layers stack), and
one shear modulus on the layer planes, stated or calculated and said which. `yield_mpa` is
the strength within the layers, `interlayer_mpa` the tension that parts them,
`interlayer_shear_mpa` the shear that slides them; each is the caller's, none is stored.

THE BUILD DIRECTION belongs to the body, in the design's own axes as modelled. It is the
call's (`print_frame.up`, or `build_axis`, the same thing), else the person's (`up` in the
`[print]` table of `project.toml`), else +Z, the body as it stands; the answer says which.
Up and down stack the same layers, so the sign moves no stress, only the layer count.

ALONG A LINE at an angle a to the build direction (the standard off-axis modulus):

    1/E(a) = sin^4 a / E_along + cos^4 a / E_across + sin^2 a cos^2 a (1/G - 2 nu / E_along)

THREE CRITERIA, each on its own (no combined one): tension across the layers against
`interlayer_mpa`, the stress within the layers (von Mises of its in-plane part) against
`yield_mpa`, and shear on the layers against `interlayer_shear_mpa` when that is stated.
The one with the lowest strength / stress GOVERNS.
"""
import math
import time

from . import fem, structural
from .stress_inputs import NotMeasured, stated

FIELDS = ("up", "build_axis", "E_across_gpa", "E_across_source", "interlayer_mpa",
          "interlayer_source", "interlayer_shear_mpa", "interlayer_shear_source",
          "G_across_gpa", "G_across_source", "layer_mm", "layer_source", "line_width_mm",
          "line_width_source")
#: The six directions set side by side, as the print check's.
UPS = (("+z", (0.0, 0.0, 1.0)), ("-z", (0.0, 0.0, -1.0)), ("+x", (1.0, 0.0, 0.0)),
       ("-x", (-1.0, 0.0, 0.0)), ("+y", (0.0, 1.0, 0.0)), ("-y", (0.0, -1.0, 0.0)))

TENSION, WITHIN, SHEAR = ("tension across the layers", "stress within the layers",
                          "shear on the layers")
#: The criterion a buckling answer adds: the whole stress against the yield stress, which
#: is what a member squeezed across its layers reaches (nothing pulls them apart).
WHOLE = "whole von Mises stress"
#: criterion -> the argument its strength is given in.
STRENGTH_OF = {TENSION: "interlayer_mpa", WITHIN: "yield_mpa", SHEAR: "interlayer_shear_mpa",
               WHOLE: "yield_mpa"}

NOT_MODELLED = ("the printed layers were not modelled: the same stiffness and strength in every "
                "direction (`print_frame` models them)")


def r(value, places=4):
    return round(float(value), places) + 0.0


# ── the build direction ─────────────────────────────────────────────────────

def direction(raw, name):
    """The unit vector of `x`, `-z`, `+y` or [x, y, z]; NotMeasured with a sentence."""
    if isinstance(raw, str):
        word = raw.strip().lower()
        sign = -1.0 if word.startswith("-") else 1.0
        word = word.lstrip("+-")
        if word not in ("x", "y", "z"):
            raise NotMeasured(f"`{name}` is x, y or z (the direction the layers stack in, the "
                              f"body's own; -x for the other way up) or a vector")
        d = [0.0, 0.0, 0.0]
        d["xyz".index(word)] = sign
        return tuple(d)
    try:
        d = structural.point(raw, name)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    length = math.sqrt(sum(c * c for c in d))
    if length == 0:
        raise NotMeasured(f"`{name}` has no length")
    return tuple(c / length for c in d)


def label(d):
    for name, axis in UPS:
        if sum(a * b for a, b in zip(axis, d)) > 1 - 1e-9:
            return name
    return "[" + ", ".join(f"{c + 0.0:.3g}" for c in d) + "]"


def same_layers(a, b):
    """Whether two build directions stack the same layers (either way up)."""
    return abs(sum(p * q for p, q in zip(a, b))) > 1 - 1e-9


def table_up(table, names):
    """(what `up` in the `[print]` table says for the bodies *names*, or None; a sentence
    when it cannot be used). `up` is one direction for every body, or a table of them by
    body."""
    raw = (table or {}).get("up")
    if raw is None:
        return None, None
    if isinstance(raw, dict):
        given = {n: raw[n] for n in names if n in raw}
        if not given:
            return None, None
    else:
        given = {n: raw for n in names} or {None: raw}
    try:
        found = [direction(v, "up") for v in given.values()]
    except NotMeasured as exc:
        return None, f"in project.toml [print], {exc}; it was not used"
    if any(not same_layers(found[0], d) for d in found[1:]):
        raise NotMeasured(
            "project.toml [print] prints these bodies different ways up ("
            + ", ".join(f"{n} {label(d)}" for n, d in zip(given, found))
            + "), and one analysis takes one direction: analyse them apart, or give "
              "`print_frame.up`")
    return found[0], None


def build_direction(frame, table, names, stands=True):
    """(unit vector, where it was stated, notes). With *stands* False (a section with no
    body) there is no "as it stands" and a direction nobody stated is None."""
    said = {k: direction(frame[k], f"print_frame.{k}") for k in ("up", "build_axis")
            if frame.get(k) is not None}
    if len(said) == 2 and not same_layers(said["up"], said["build_axis"]):
        raise NotMeasured("`print_frame.up` and `print_frame.build_axis` are two names for one "
                          "direction and were given different ones: give one")
    if said:
        key = "up" if "up" in said else "build_axis"
        return said[key], f"stated in the call (`print_frame.{key}`)", []
    d, note = table_up(table, names)
    notes = [note] if note else []
    if d is not None:
        return d, "`up` in project.toml [print]", notes
    if not stands:
        return None, None, notes
    return (0.0, 0.0, 1.0), "not stated: taken as the body stands, +Z up", notes


# ── the material ────────────────────────────────────────────────────────────

def layer_axes(d):
    """(a, b): direction 1 any line in the layer, 2 = 3 x 1 in it, 3 = build direction."""
    ref = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    a = fem.cross(ref, d)
    size = fem.norm(a)
    a = (a[0] / size, a[1] / size, a[2] / size)
    return a, fem.cross(d, a)


def parse_print_frame(frame, mat, source, table=None, names=(), stands=True):
    """The orthotropic constants of a printed body from `print_frame` (`FIELDS`). `E_gpa`
    is the modulus ALONG the layers, `yield_mpa` the strength along them. Each number is
    used with its source shown, as E is; a missing modulus across is NOT MEASURED, a
    missing strength costs only what is judged by it. *table* is the project's `[print]`
    table. `mat["nu"]` may be None (the closed forms need a ratio only at an angle)."""
    if not isinstance(frame, dict):
        raise NotMeasured("`print_frame` is {up, E_across_gpa, E_across_source, "
                          "interlayer_mpa, interlayer_source}")
    extra = set(frame) - set(FIELDS)
    if extra:
        raise NotMeasured(f"`print_frame` has no field {sorted(extra)[0]!r}; its fields are "
                          f"{', '.join(sorted(FIELDS))}")
    d, origin, notes = build_direction(frame, table, names, stands)
    if d is None:
        raise NotMeasured("`print_frame.up` is needed: a section given by its sizes has no "
                          "body to stand on a bed. The member runs along x and the load acts "
                          "along z, so up z stacks the layers through its depth and up x "
                          "across its length")

    def figure(key, unit, src):
        if frame.get(key) is None:
            return None
        return stated(frame[key], frame.get(src) or source, f"print_frame.{key}", unit)

    across = stated(frame.get("E_across_gpa"), frame.get("E_across_source") or source,
                    "print_frame.E_across_gpa", "GPa")
    E1, E3 = mat["E"][0] * 1000.0, across[0] * 1000.0
    nu = mat["nu"][0] if mat.get("nu") is not None else None
    assumptions = [
        f"orthotropic print: {mat['E'][0]:g} GPa along the layers (both in-plane directions "
        f"alike), {across[0]:g} GPa across them along the build axis "
        f"{[r(c) for c in d]} ({origin})"]
    G = figure("G_across_gpa", "GPa", "G_across_source")
    constants = None
    if nu is not None:
        assumptions.append(f"Poisson's ratio {nu:g} in every plane (nu12 = nu13 = nu23; the "
                           f"minor ratios follow from symmetry)")
        if G is None:
            assumptions.append(
                f"the shear modulus across the layers is calculated, E_across / 2(1 + nu) = "
                f"{E3 / (2.0 * (1.0 + nu)) / 1000:.4g} GPa (an isotropic relation the layers "
                f"need not follow; give `G_across_gpa` with a source to use a measured one)")
        G13 = G[0] * 1000.0 if G else E3 / (2.0 * (1.0 + nu))
        if nu * nu * E1 / E3 >= 1.0 or nu >= 1.0:
            raise NotMeasured("these moduli and this Poisson's ratio make no stable material "
                              "(nu13^2 E1/E3 must stay below 1)")
        constants = (E1, E1, E3, nu, nu, nu, E1 / (2.0 * (1.0 + nu)), G13, G13)
    return {"axes": layer_axes(d), "build": d, "constants": constants, "mat": mat,
            "E_across": across, "G": G,
            "G_across": {"value": G[0], "source": G[2]} if G else None,
            "interlayer": figure("interlayer_mpa", "MPa", "interlayer_source"),
            "interlayer_shear": figure("interlayer_shear_mpa", "MPa", "interlayer_shear_source"),
            "from": origin, "notes": notes, "table": dict(table or {}),
            "layer": {k: frame[k] for k in ("layer_mm", "layer_source", "line_width_mm",
                                            "line_width_source") if frame.get(k) is not None},
            "source": source, "assumptions": assumptions}


def oriented(frame, d):
    """The same print with the build direction *d* (a unit vector): another way up, or the
    body turned."""
    return {**frame, "build": tuple(d), "axes": layer_axes(d)}


def figures(frame):
    """The frame's own numbers by name, for the list of the caller's estimates."""
    return {"print_frame.E_across_gpa": frame["E_across"],
            "print_frame.G_across_gpa": frame["G"],
            "print_frame.interlayer_mpa": frame["interlayer"],
            "print_frame.interlayer_shear_mpa": frame["interlayer_shear"]}


def scaled(materials, frame):
    """{region: isotropic fem.Material} (an infill's walls, core and mixed elements) made
    layered: every modulus of the solid's by the ratio the region's modulus has to it."""
    from dataclasses import replace
    c = frame["constants"]
    out = {}
    for region, m in materials.items():
        k = m.E_mpa / c[0]
        out[region] = replace(m, ortho=tuple(v * k for v in c[:3]) + c[3:6]
                              + tuple(v * k for v in c[6:]), axes=frame["axes"])
    return out


def angle_deg(a, b):
    """The angle between two LINES, 0 to 90."""
    dot = abs(sum(p * q for p, q in zip(a, b))) / (fem.norm(a) * fem.norm(b))
    return math.degrees(math.acos(min(1.0, dot)))


def modulus_along(frame, line):
    """(modulus in GPa along *line*, its angle to the build direction, how it was got)."""
    E1, E3 = frame["mat"]["E"][0], frame["E_across"][0]
    angle = angle_deg(line, frame["build"])
    if angle < 1e-4:
        return E3, 0.0, "straight across the layers, so `E_across_gpa`"
    if angle > 90 - 1e-4:
        return E1, 90.0, "along the layers, so `E_gpa`"
    if frame["constants"] is None:
        raise NotMeasured(f"the member runs {angle:.3g} deg from the build direction: its "
                          f"modulus there needs `poisson`, which was not given")
    G, nu = frame["constants"][7] / 1000.0, frame["constants"][3]
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    e = 1.0 / (s ** 4 / E1 + c ** 4 / E3 + s * s * c * c * (1.0 / G - 2.0 * nu / E1))
    return e, angle, (f"off-axis modulus of a transversely isotropic material, 1/E = "
                      f"sin^4/E_along + cos^4/E_across + sin^2 cos^2 (1/G - 2 nu/E_along), "
                      f"with G {G:.4g} GPa "
                      + ("stated" if frame["G"] else "CALCULATED as E_across / 2(1 + nu)"))


# ── a stress seen by the layers ─────────────────────────────────────────────

def layer_stresses(s, d):
    """(normal stress across the layers, shear on the layer plane, von Mises of the
    stress within the layers) of one stress (sxx syy szz sxy syz szx) for build
    direction d. The normal across is n.S.n (positive pulls layers apart); the shear
    is the in-plane part of the traction on the layer plane; the in-layer stress is
    the stress with every component touching n removed (P S P, P = I - n n)."""
    sxx, syy, szz, sxy, syz, szx = s
    S = ((sxx, sxy, szx), (sxy, syy, syz), (szx, syz, szz))
    t = [sum(S[i][j] * d[j] for j in range(3)) for i in range(3)]
    snn = sum(t[i] * d[i] for i in range(3))
    shear = math.sqrt(max(0.0, sum(t[i] * t[i] for i in range(3)) - snn * snn))
    P = [[(1.0 if i == j else 0.0) - d[i] * d[j] for j in range(3)] for i in range(3)]
    PS = [[sum(P[i][k] * S[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    Q = [[sum(PS[i][k] * P[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    in_layer = fem.von_mises((Q[0][0], Q[1][1], Q[2][2], Q[0][1], Q[1][2], Q[2][0]))
    return snn, shear, in_layer


def lies(angle):
    """In words, a stress *angle* degrees from the build direction."""
    if angle is None:
        return "nowhere: no stress there"
    if angle < 45:
        return "across the layers" if angle < 10 else "nearer across the layers than along them"
    return "along the layers" if angle > 80 else "nearer along the layers than across them"


# ── which criterion governs ─────────────────────────────────────────────────

def strengths(frame, yld):
    return {TENSION: frame["interlayer"], WITHIN: yld, SHEAR: frame["interlayer_shear"]}


def govern(found, strength, optional=(SHEAR,)):
    """Each criterion judged by its own strength, and the one that governs.

    *found* is {criterion: (MPa, where)}, *strength* {criterion: (MPa, tag, source) or
    None}. A criterion with no strength is not judged; without one that is not *optional*
    which criterion governs is NOT MEASURED, and the lowest of the judged is still given."""
    rows, lacking = [], []
    for name, (value, at) in found.items():
        row = {"criterion": name, "stress_mpa": None if value is None else r(value, 3)}
        if at is not None:
            row["at_mm"] = at
        have = strength.get(name)
        if have is None:
            row["judged"] = f"NOT MEASURED: no `{STRENGTH_OF[name]}` was given"
            if name not in optional:
                lacking.append(STRENGTH_OF[name])
        else:
            row.update(strength_mpa=have[0], source=have[2], safety_factor=(
                r(have[0] / value, 3) if value and value > 1e-9 else None))
        rows.append(row)
    judged = [w for w in rows if w.get("safety_factor") is not None]
    low = min(judged, key=lambda w: w["safety_factor"]) if judged else None
    out = {"criteria": rows, "governs": None, "safety_factor": None}
    if lacking:
        out["governs_note"] = (f"NOT MEASURED: which criterion governs needs "
                               f"{' and '.join(f'`{k}`' for k in lacking)}")
        if low:
            out["lowest_judged"] = {k: low[k] for k in ("criterion", "safety_factor")}
    elif low:
        out.update(governs=low["criterion"], safety_factor=low["safety_factor"])
    else:
        out["governs_note"] = "nothing loads the layers here"
    return out


def material_block(frame, yld):
    """What every answer that models the layers says of the material: the direction and
    where it was stated, the figures along and across, the softest and weakest direction."""
    along, across = frame["mat"]["E"], frame["E_across"]
    up = label(frame["build"])
    soft, stiff = min(along[0], across[0]), max(along[0], across[0])
    block = {
        "build_axis": [r(c) for c in frame["build"]], "up": up, "direction_from": frame["from"],
        "E_across_gpa": {"value": across[0], "source": across[2]},
        "G_across_gpa": frame["G_across"],
        "E_along_gpa": {"value": along[0], "source": along[2]},
        "softest": ("alike in every direction" if soft == stiff else
                    f"{'across' if across[0] < along[0] else 'within'} the layers: "
                    f"{soft:g} GPa against {stiff:g}")}
    if frame["constants"]:
        block["G_across_used_gpa"] = {"value": r(frame["constants"][7] / 1000.0),
                                      "from": "stated" if frame["G"] else
                                      "calculated, E_across / 2(1 + nu)"}
    tie = frame["interlayer"]
    block["strength_mpa"] = {name: None if have is None else {"value": have[0], "source": have[2]}
                             for name, have in strengths(frame, yld).items()}
    lacking = [k for k, v in (("interlayer_mpa", tie), ("yield_mpa", yld)) if v is None]
    if lacking:
        block["weakest"] = f"NOT MEASURED: needs {' and '.join(f'`{k}`' for k in lacking)}"
    elif tie[0] == yld[0]:
        block["weakest"] = f"alike: {tie[0]:g} MPa across the layers and within them"
    else:
        weak = tie[0] < yld[0]
        block["weakest"] = (f"{'across the layers (along ' + up + ')' if weak else 'within the layers'}"
                            f": {min(tie[0], yld[0]):g} MPa in tension against "
                            f"{max(tie[0], yld[0]):g}")
    if frame["notes"]:
        block["notes"] = list(frame["notes"])
    return block


# ── six ways up, side by side ───────────────────────────────────────────────

def six_ways(frame, base, solve, deadline, seconds):
    """One row per axis up, the mesh and boundary reused: opposite ways up stack the same
    layers, so at most three solves, one fewer when the analysed direction is an axis.
    *base* is the analysed row, *solve(frame)* makes another, *seconds* what one costs. One
    that would not fit what is left of the time limit is not started, and says so."""
    done = [(frame["build"], base)]
    rows = []
    for name, up in UPS:
        row = next((got for d, got in done if same_layers(d, up)), None)
        if row is None:
            left = deadline - time.monotonic()
            started = time.monotonic()
            try:
                if left < 1.2 * seconds + 1.0:
                    raise NotMeasured(f"about {seconds:.0f} s are needed and {max(0, left):.0f} s "
                                      f"were left")
                row = solve(oriented(frame, up))
                seconds = max(seconds, time.monotonic() - started)
            except (fem.Unavailable, NotMeasured) as exc:
                row = {"complete": False, "why": f"NOT REACHED in the time limit: {exc}"
                       if time.monotonic() + 1.0 > deadline or left < 1.2 * seconds + 1.0
                       else f"NOT MEASURED: {exc}"}
            done.append((up, row))
        rows.append({"up": name, **row})
    return rows


def compare(rows, base):
    """Mark in each row what another way up would change against *base* ({governs,
    safety_factor}), and list those that change anything."""
    changed = []
    for row in rows:
        if not row["complete"]:
            continue
        what = []
        if row.get("governs") != base.get("governs"):
            what.append(f"what governs ({row.get('governs')} instead of {base.get('governs')})")
        a, b = row.get("safety_factor"), base.get("safety_factor")
        if a is not None and b is not None and (a >= 1) != (b >= 1):
            what.append(f"the verdict (safety factor {a:.3g} instead of {b:.3g})")
        row["changes"] = what
        if what:
            changed.append({"up": row["up"], "changes": what})
    return changed


def orientation_words(rows, base_up, columns, changed):
    """The orientation line: *columns* are [(key, words)]."""
    def cell(row, key):
        v = row.get(key)
        return "-" if v is None else (f"{v:.4g}" if isinstance(v, (int, float)) else str(v))
    text = (f"Each axis up in turn (none is chosen; {base_up} was analysed), as "
            + " / ".join(w for _, w in columns) + ": "
            + " | ".join(row["up"] + " " + (" / ".join(cell(row, k) for k, _ in columns)
                                            if row["complete"] else row["why"])
                         for row in rows))
    if changed:
        text += ". Would change: " + "; ".join(f"{c['up']} {', '.join(c['changes'])}"
                                               for c in changed)
    elif all(row["complete"] for row in rows) and any("changes" in row for row in rows):
        text += ". None changes the verdict or what governs"
    return text


# ── the closed forms: a member of one section ───────────────────────────────

#: The largest transverse shear stress over the mean, V / A (Jourawski).
YIELDING = "yielding"
SHEAR_PEAK = {"rect": 1.5, "circle": 4.0 / 3.0}


def beam_layers(answer, build, frame, section, case):
    """What a bent member's layers carry and which criterion governs: at the outer fibre in
    tension (M c / I along the member) and at the middle of its depth (the transverse shear,
    for a rectangle or a round bar). *answer* is `structural.beam`'s, *build* the build
    direction as (along the member, across its width, along the load)."""
    from .structural import BEAM_CASES
    kind = BEAM_CASES[case][0]
    ends = answer["reactions"]
    force = ends["force_n"] if kind == "cantilever" else ends["each_end_n"]
    peak = SHEAR_PEAK.get(next(iter(section)))
    fibre = layer_stresses((answer["max_bending_stress_mpa"], 0, 0, 0, 0, 0), build)
    slide = 0.0 if peak is None else peak * force / answer["area_mm2"]
    middle = layer_stresses((0, 0, 0, 0, 0, slide), build)
    found = {TENSION: (max(fibre[0], middle[0], 0.0), None),
             WITHIN: (max(fibre[2], middle[2]), None), SHEAR: (max(fibre[1], middle[1]), None)}
    out = govern(found, strengths(frame, frame.get("yield")))
    angle = r(angle_deg((1.0, 0.0, 0.0), build), 1)
    out["critical"] = {"read_at": "the outer fibre in tension, at the largest moment",
                       "main_stress_mpa": r(answer["max_bending_stress_mpa"], 3),
                       "main_stress_is": "tension",
                       "angle_to_build_deg": angle, "lies": lies(angle)}
    out["transverse_shear_mpa"] = r(slide, 3) if peak else (
        "NOT MEASURED: the largest shear stress is worked out for a rectangle and a round bar "
        "only, so the shear on the layers counts the bending stress alone")
    out["layer_at_critical"] = {"status": "NOT MEASURED", "why": "the closed form has a section, "
                                "not a place on the body: `stress` names the layer"}
    tension, within, shear = (found[k][0] for k in (TENSION, WITHIN, SHEAR))
    out["says"] = (
        (f"{out['governs']} governs (safety factor {out['safety_factor']:.3g})" if out["governs"]
         else out["governs_note"])
        + f"; across the layers {tension:.3g} MPa tension, within them {within:.3g}, shear on them "
          f"{shear:.3g}; the bending tension lies {out['critical']['lies']} ({angle:g} deg to the "
          f"build direction)")
    return out


def column_layers(answer, build, frame):
    """What a column's layers carry when it buckles, and whether it buckles first: straight,
    it is only pressed, so nothing pulls the layers apart; at an angle they can slide."""
    yld, critical = frame.get("yield"), answer["critical_load_n"]
    load = answer["euler_load_n"]
    press = load / answer["area_mm2"]
    across, slide, _ = layer_stresses((-press, 0, 0, 0, 0, 0), build)
    angle = r(angle_deg((1.0, 0.0, 0.0), build), 1)
    out = {"criteria": [], "governs": None, "safety_factor": None,
           "critical": {"read_at": "the whole section, pressed at the Euler load",
                        "main_stress_mpa": r(-press, 3), "main_stress_is": "compression",
                        "angle_to_build_deg": angle,
                        "lies": lies(angle)},
           "compression_across_layers_mpa": r(max(0.0, -across), 3)}
    low = None
    if yld is not None:
        low = (YIELDING, yld[0] / press)
        out["criteria"].append({"criterion": WHOLE, "stress_mpa": r(press, 3),
                                "strength_mpa": yld[0], "source": yld[2],
                                "safety_factor": r(yld[0] / press, 3)})
    shear = {"criterion": SHEAR, "stress_mpa": r(slide, 3)}
    if frame["interlayer_shear"] is None:
        shear["judged"] = "NOT MEASURED: no `interlayer_shear_mpa` was given"
    elif slide > 1e-9:
        f = frame["interlayer_shear"][0] / slide
        shear.update(strength_mpa=frame["interlayer_shear"][0],
                     source=frame["interlayer_shear"][2], safety_factor=r(f, 3))
        if low is None or f < low[1]:
            low = (SHEAR, f)
    out["criteria"].append(shear)
    if yld is None:
        out["governs_note"] = "NOT MEASURED: whether it buckles or yields first needs `yield_mpa`"
    elif low[1] < 1:
        out["governs"] = low[0]
    else:
        # Euler holds only past a slenderness: under it the column yields first even where
        # the Euler load is the lower
        out["governs"] = "buckling" if critical is not None else YIELDING
    stated_load = answer["inputs"]["load_n"]
    if out["governs"] and stated_load:
        first = load * low[1] if out["governs"] != "buckling" else load
        out["safety_factor"] = r(first / stated_load, 3)
    out["layer_at_critical"] = {"status": "NOT MEASURED", "why": "a column in closed form has no "
                                "one critical place: `stress` or `buckling` names the layer"}
    out["says"] = ((f"{out['governs']} governs" + (
        f" (safety factor {out['safety_factor']:.3g})" if out["safety_factor"] else "")
        if out["governs"] else out["governs_note"])
                   + (f"; the layers are pressed together ({out['compression_across_layers_mpa']:.3g} "
                      f"MPa at the Euler load), not pulled apart, until it bows; `yield_mpa`, the "
                      f"strength within the layers, is taken for the pressing too")
                   + (f"; shear on them {slide:.3g} MPa" if slide > 1e-9 else ""))
    return out
