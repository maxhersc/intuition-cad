"""The layers of a printed part in a finite-element answer (`layers.py` holds the rules):
the stress across and within them, which criterion governs, the layer at the critical
point, the way up the print-ready export would choose, and the same solve with each axis
up. Used by `stress`, `modal` and `buckling`; the closed forms use `closed_form`.

Reads and never writes. Units: mm, N, MPa, degrees.
"""
import math

import FreeCAD as App

from . import fem, layers, mesh as _mesh, model, print_inputs, print_plate
from .layers import PRESSED, SHEAR, TENSION, WHOLE, WITHIN, r
from .stress_inputs import CONSTRAINT_BAND, NotMeasured, estimate_words

V = App.Vector
SHORT = {TENSION: "tension_across_layers_mpa", WITHIN: "within_layers_mpa",
         SHEAR: "shear_on_layers_mpa", WHOLE: "von_mises_mpa",
         PRESSED: "compression_across_layers_mpa"}


def not_modelled(out, obj, frame, table):
    """One fact in the summary, only where the person has a `[print]` table, the body is
    made here and nothing said how its layers lie."""
    from . import kinds
    if frame is None and table and out.get("measured", True) and kinds.kind_of(obj)[0] == "made":
        out["summary"] += f". {layers.NOT_MODELLED[0].upper()}{layers.NOT_MODELLED[1:]}"


# ── the stress field, by layer ──────────────────────────────────────────────

def by_layer(stresses, d):
    """(normal stress across, shear on the layers, von Mises within them) per node, as
    `layers.layer_stresses` for the whole field at once."""
    import numpy as np
    s = np.asarray(stresses, float)
    d = np.asarray(d, float)
    S = s[:, [0, 3, 5, 3, 1, 4, 5, 4, 2]].reshape(-1, 3, 3)
    t = S @ d
    snn = t @ d
    shear = np.sqrt(np.maximum(0.0, (t * t).sum(1) - snn * snn))
    P = np.eye(3) - np.outer(d, d)
    Q = P @ S @ P
    dev = Q - np.trace(Q, axis1=1, axis2=2)[:, None, None] / 3.0 * np.eye(3)
    return snn, shear, np.sqrt(1.5 * (dev * dev).sum((1, 2)))


def main_stress(s, d, tension=False):
    """(the principal stress largest in size, or with *tension* the largest pull, in MPa
    (negative: compression); the angle of its line to the build direction in degrees, or
    None when there is none) of one stress."""
    import numpy as np
    sxx, syy, szz, sxy, syz, szx = s
    values, lines = np.linalg.eigh(np.array([[sxx, sxy, szx], [sxy, syy, syz], [szx, syz, szz]]))
    main = values[2] if tension or values[2] >= -values[0] else values[0]
    if abs(main) <= 1e-9 or (tension and main < 0):
        return float(main), None
    # two or three equal ones act in every line of their plane: the one nearest the build
    # direction is the one the layers feel
    near = lines[:, abs(values - main) <= 1e-6 * abs(main)]
    along = near @ (near.T @ np.asarray(d, float))
    if np.linalg.norm(along) < 1e-9:
        return float(main), 90.0
    return float(main), layers.angle_deg(tuple(along), d)


class Reader:
    """Reads a solved stress field by layer: where each figure peaks, and away from the
    fixed and loaded faces, over the printed nodes only."""

    def __init__(self, mdl, mesh, constrained, away, nodes=None):
        self.mdl, self.mesh, self.constrained, self.away = mdl, mesh, constrained, away
        self.nodes = None if nodes is None or len(nodes) == len(mesh.nodes) else set(nodes)

    def spot(self, values):
        from .stress import _far_peak, _pt
        values = [float(v) for v in values]
        if self.nodes is not None:
            values = [v if i in self.nodes else -1.0 for i, v in enumerate(values)]
        top = max(range(len(values)), key=values.__getitem__)
        far = _far_peak(self.mdl, self.mesh, values, self.constrained, self.away)
        if far is not None and values[far] < 0:
            far = None
        return {"peak_mpa": r(values[top], 3), "at_mm": _pt(self.mesh.nodes[top]),
                "away_from_constraints_mpa": None if far is None else r(values[far], 3),
                "away_at_mm": None if far is None else _pt(self.mesh.nodes[far]),
                "_node": top if far is None else far}

    def read(self, stresses, frame, yld, whole=False):
        """{spots, governs block, critical} of the field for one build direction."""
        import numpy as np
        snn, shear, within = by_layer(stresses, frame["build"])
        spots = {TENSION: self.spot(np.maximum(snn, 0.0)), WITHIN: self.spot(within),
                 SHEAR: self.spot(shear)}
        strength = layers.strengths(frame, yld)
        if whole:
            spots[WHOLE] = self.spot([fem.von_mises(s) for s in stresses])
            strength[WHOLE] = yld
        squeeze = self.spot(np.maximum(-snn, 0.0))
        if not whole:       # the whole von Mises stress counts the pressing already
            spots[PRESSED], strength[PRESSED] = squeeze, yld
        found = {name: (figure(s), s["at_mm"] if s["away_at_mm"] is None else s["away_at_mm"])
                 for name, s in spots.items()}
        judged = layers.govern(found, strength)
        # the critical point: where the governing criterion peaks, else where the stress
        # that is highest does
        key = judged["governs"] or max(found, key=lambda n: found[n][0])
        node = spots[key]["_node"]
        main, angle = main_stress(stresses[node], frame["build"], key == TENSION)
        critical = {"at_mm": found[key][1], "read_at": key,
                    "main_stress_mpa": r(main, 3),
                    "main_stress_is": "compression" if main < 0 else "tension",
                    "angle_to_build_deg": None if angle is None else r(angle, 1),
                    "lies": layers.lies(angle)}
        critical["read"] = ("away from the constraints" if spots[key]["away_at_mm"] is not None
                            else "at the peak, near a constraint: it moves with the mesh")
        for s in (*spots.values(), squeeze):
            s.pop("_node", None)
        return {"spots": spots, "squeeze": squeeze, "judged": judged, "critical": critical}


def figure(spot):
    """The figure to judge: away from the constraints, else the peak."""
    away = spot["away_from_constraints_mpa"]
    return spot["peak_mpa"] if away is None else away


def printed_nodes(mdl, mesh, mats, frame):
    """The nodes of the bodies the frame covers: one given its own entry in `materials` is
    not printed with it."""
    if not mdl.several:
        return None
    covered = {b for b, m in enumerate(mats) if m is frame["mat"]}
    if len(covered) == len(mats):
        return None
    out = set()
    for e, tet in enumerate(mesh.tets):
        if mdl.region_body[mesh.regions[e]] in covered:
            out.update(tet)
    return out


# ── where the layers cross the critical point ───────────────────────────────

def layer_at(shape, frame, point, fill=None):
    """The layer the critical point lies in: its number from the bed, its height and its
    printed area (one section of the solid at that layer's middle, as the print check
    makes). Without a layer height this alone is NOT MEASURED."""
    from . import print_check, print_slice
    own, table = frame["layer"], frame["table"]
    asked = {"source": frame["source"]} if frame["source"] else {}
    for key in ("layer_mm", "line_width_mm"):
        side = own if own.get(key) is not None else table
        if side.get(key) is not None:
            src = print_inputs.SOURCE_KEY[key]
            asked[key] = side[key]
            asked[src] = side.get(src) or (frame["source"] if side is own else None)
    settings, problems = print_inputs.parse(asked)
    if "layer_mm" not in settings:
        return {"status": "NOT MEASURED", "why": "; ".join(
            problems + ["which layer the critical point is in needs `layer_mm` (in "
                        "`print_frame`, or in `[print]` of project.toml)"])}
    h = settings["layer_mm"].value
    turned = print_check._turned(shape, frame["build"])
    box = model.bbox(turned)
    height = sum(a * b for a, b in zip(point, frame["build"])) - box.ZMin
    count = max(1, int(math.ceil((box.ZMax - box.ZMin) / h - 0.5 - 1e-9)))
    index = min(count - 1, max(0, int(height / h + 1e-6)))
    out = {"layer": index + 1, "of": count, "z_mm": [r(index * h), r((index + 1) * h)],
           "point_height_mm": r(height, 3), "counted_from": f"the bed, {layers.label(frame['build'])} up",
           "settings": print_inputs.describe(settings)}
    region = print_check.section_at(print_slice, turned, box.ZMin + (index + 0.5) * h)
    if region is None:
        out["area_note"] = "NOT MEASURED: that layer's section could not be read"
        return out
    out["area_mm2"] = r(region.area, 3)
    if "line_width_mm" in settings:
        thin = sum(p.area for p in print_slice.narrower_than(region, settings["line_width_mm"].value))
        out["narrower_than_a_line_mm2"] = r(thin, 3)
    if fill is not None:
        # the core: deeper than the wall from the outline, and covered above and below
        core = region.buffer(-fill["wall_mm"], join_style="mitre")
        for away in (-fill["wall_mm"], fill["wall_mm"]):
            z = box.ZMin + (index + 0.5) * h + away
            cover = print_check.section_at(print_slice, turned, z) \
                if box.ZMin < z < box.ZMax else print_slice.empty()
            if cover is None:
                return out
            core = core.intersection(cover)
        out["laid_mm2"] = r(region.area - core.area * (1 - fill["fraction"]), 3)
        out["laid_was"] = f"walls and skins whole, {fill['percent']:g} % of the core inside them"
    return out


def layer_words(at):
    if "layer" not in at:
        return "in which layer: NOT MEASURED (no layer height, `layer_mm`)"
    area = f", {at['area_mm2']:g} mm2" if "area_mm2" in at else ""
    laid = f" ({at['laid_mm2']:g} laid)" if "laid_mm2" in at else ""
    return f"in layer {at['layer']} of {at['of']} (z {at['z_mm'][0]:g}-{at['z_mm'][1]:g} mm{area}{laid})"


# ── the way up the export would choose ──────────────────────────────────────

def export_side(shape, frame, names):
    """What `export` with `format: "print"` would put up for this body, printed on its
    own: the project's `up`, else the side `print_plate.choose` takes. {up, differs, says}
    or None when it cannot be told."""
    stated_up, _ = _quiet_table(frame, names)
    if stated_up is not None:
        up, why = stated_up, "`up` in project.toml [print]"
    else:
        try:
            points, triangles, flats, _ = _mesh.for_print(shape)
            lean = frame["table"].get("overhang_deg")
            if isinstance(lean, bool) or not isinstance(lean, (int, float)) or not 0 <= lean < 90:
                lean = print_plate.OVERHANG_DEG
            up, _ = print_plate.choose(points, triangles, _mesh.largest(flats), lean)
        except Exception:
            return None
        why = "the least to support, from geometry alone"
    differs = not layers.same_layers(up, frame["build"])
    says = f"the print-ready export would stand it {layers.label(up)} up ({why})"
    if differs:
        says += f", not {layers.label(frame['build'])} as analysed: its layers would run another way"
    return {"up": layers.label(up), "differs": differs, "says": says}


def _quiet_table(frame, names):
    try:
        return layers.table_up(frame["table"], names)
    except NotMeasured:
        return None, None


# ── the answers ─────────────────────────────────────────────────────────────

def _export_words(out, mdl, frame):
    if mdl.several:
        return
    side = export_side(mdl.placing.built[0], frame, mdl.names)
    if side is not None:
        out["print"]["export"] = side
        if side["differs"]:
            out["summary"] += f"; {side['says']}"


def _judged_words(judged, critical):
    if judged["governs"]:
        text = (f"{judged['governs']} governs (safety factor {judged['safety_factor']:.3g}, read "
                f"{critical['read']})")
    else:
        text = judged["governs_note"]
    angle = critical["angle_to_build_deg"]
    if angle is not None:
        text += (f", the main stress there {abs(critical['main_stress_mpa']):.3g} MPa of "
                 f"{critical['main_stress_is']} at {angle:g} deg to the build direction: it lies "
                 f"{critical['lies']}")
    return text


def _rounded(spot, strength, key):
    """One criterion as the `print` block has always given it."""
    row = dict(spot, judged_against=None)
    if strength is not None:
        row["judged_against"] = {key: strength[0], "source": strength[2],
                                 "guessed": strength[1] == "guess"}
        row["safety_factor"] = r(strength[0] / spot["peak_mpa"], 3) if spot["peak_mpa"] > 0 else None
        if spot["away_from_constraints_mpa"]:
            row["safety_factor_away_from_constraints"] = r(
                strength[0] / spot["away_from_constraints_mpa"], 3)
    return row


def stress_answer(out, mdl, setup, fields, frame, constrained, away, yld, mats, fill=None,
                  depth=None):
    """The `print` block of a `stress` answer. With an infill, the layers are judged in the
    solid walls; the core's pull across its layers is given apart (`_core`)."""
    nodes = printed_nodes(mdl, setup.mesh, mats, frame)
    if fill is not None:
        nodes = [i for i, d in enumerate(depth) if d <= fill["wall_mm"] + 1e-6]
    reader = Reader(mdl, setup.mesh, constrained, away, nodes)
    got = reader.read(fields.s, frame, yld)
    spots, judged = got["spots"], got["judged"]
    strength = frame["interlayer"]
    pull = _rounded(spots[TENSION], strength, "interlayer_mpa")
    across = {"tension_across_layers": spots[TENSION], "shear_on_layers": spots[SHEAR],
              "compression_across_layers": got["squeeze"],
              "judged_against": pull["judged_against"]}
    if strength is None:
        across["safety_factor_note"] = ("NOT MEASURED: no `interlayer_mpa` was given, so the "
                                        "layers' bond is not judged")
    else:
        across.update({k: v for k, v in pull.items() if k.startswith("safety_factor")})
    if frame["interlayer_shear"] is not None:
        across["shear_judged"] = {k: v for k, v in _rounded(
            spots[SHEAR], frame["interlayer_shear"], "interlayer_shear_mpa").items()
            if k.startswith(("safety_factor", "judged"))}
    along = _rounded(spots[WITHIN], yld, "yield_mpa")
    if yld is None:
        along["safety_factor_note"] = ("NOT MEASURED: no `yield_mpa` was given for the "
                                       "strength along the layers")
    out["print"] = {**layers.material_block(frame, yld), "across_layers": across,
                    "along_layers": along, **{k: v for k, v in judged.items()},
                    "critical": got["critical"],
                    "layer_at_critical": layer_at(*_as_printed(mdl, got["critical"]["at_mm"], mats, frame),
                                                  fill)}
    out["assumptions"] = [a for a in out["assumptions"] if not a.startswith("linear elastic")]
    out["assumptions"].insert(0, "linear elastic and small displacement; "
                              + ("the walls and the infill as said below" if fill is not None else
                                 "the solid is fully dense (infill is ignored)"))
    out["assumptions"] += frame["assumptions"]
    out["assumptions"].append(
        "the tension across the layers is judged against the interlayer strength, the stress "
        "within the layers (von Mises of its in-plane part) against `yield_mpa`; the shear on "
        "the layers is reported and judged against "
        + ("`interlayer_shear_mpa`" if frame["interlayer_shear"] else "nothing")
        + "; each on its own (no combined criterion); pressing across the layers is judged "
          "against `yield_mpa`, the strength within them, for want of one of its own")
    if yld is not None:
        # the factor every `stress` answer has knows no layers: not the layers' verdict
        out["safety_factor_is"] = ("the whole von Mises stress against `yield_mpa`, as if the "
                                   "strength were alike in every direction; the layers' own is "
                                   "`print.safety_factor`")
        out["summary"] = out["summary"].replace(
            "; safety factor ", "; were it as strong across its layers as along them, safety "
                                "factor ", 1)
    if mdl.several and nodes is not None:
        out["assumptions"].append("a body with its own entry in `materials` is not taken as "
                                  "printed: its own modulus, the same in every direction. On the "
                                  "face it shares with a printed one a node's stress is the "
                                  "average of both")
    p_val, a_val = pull["peak_mpa"], pull["away_from_constraints_mpa"]
    bond = across.get("safety_factor_away_from_constraints") or across.get("safety_factor")
    text = (f"; across the layers {p_val:.2f} MPa tension at the peak"
            + (f", {a_val:.2f} away from constraints" if a_val is not None else "")
            + (f" (interlayer strength {strength[0]:g} MPa: "
               + (f"safety factor {bond})" if bond else "nothing there to part them)")
               if strength else " (not judged: no interlayer strength given)")
            + f"; within the layers {along['peak_mpa']:.2f} MPa"
            + f"; layers stacked along {layers.label(frame['build'])} ({frame['from']}): "
            + _judged_words(judged, got["critical"])
            + ", " + layer_words(out["print"]["layer_at_critical"])
            + (f"; {judged['not_judged']}" if "not_judged" in judged else ""))
    if figure(got["squeeze"]) > 1.1 * figure(spots[TENSION]) + 0.01:
        text += (f"; the layers are pressed together harder ({figure(got['squeeze']):.3g} MPa) "
                 f"than pulled apart"
                 + ("" if yld is not None else ", NOT judged (no `yield_mpa`)"))
    if fill is not None:
        text += _core(out, reader, fields, frame, fill, depth, setup)
    out["summary"] += text
    _export_words(out, mdl, frame)
    return reader


def _as_printed(mdl, point, mats, frame):
    """(solid, frame, point) of the printed body the critical point is in or on, as BUILT:
    the layers are the body's own, whatever pose it is analysed in."""
    b = 0
    if mdl.several:
        import Part
        v = Part.Vertex(V(*point))
        b = min((k for k, m in enumerate(mats) if m is frame["mat"]),
                key=lambda k: mdl.shapes[k].distToShape(v)[0])
    return mdl.placing.built[b], frame, mdl.placing.as_built(b, point)


def _core(out, reader, fields, frame, fill, depth, setup):
    """The infill's own pull across the layers, which has no strength anybody could work
    out from the percentage: the cells part at their necks. What can be said is a ceiling."""
    from .stress import _pt
    ratio = frame["E_across"][0] / frame["mat"]["E"][0]
    k = fill["E_core"][0] / frame["mat"]["E"][0]
    ceiling = fill["fraction"] * frame["E_across"][0]
    said = (f"the walls are layered solid and the core is layered too, softer by one factor in "
            f"every direction ({k:.3g}, from the infill's modulus), so it keeps the walls' "
            f"{ratio:.3g} across / along ratio: an ESTIMATE. A pattern whose walls run straight "
            f"up (grid, lines, honeycomb) is stiffer along the build than that, at most "
            f"{fill['percent']:g} % of E_across = {ceiling:.3g} GPa")
    out["assumptions"].append(said)
    core = {"E_across_gpa": {"value": r(k * frame["E_across"][0]),
                             "source": "calculated, an ESTIMATE: E_across x the infill's modulus "
                                       "/ `E_gpa`"},
            "E_across_at_most_gpa": r(ceiling),
            "strength_across": "NOT MEASURED: an infill's bond across its layers does not follow "
                               "from its percentage (its cells part at their necks); a coupon of "
                               "it pulled along the build direction would give it"}
    h = setup.h
    inside = [i for i, d in enumerate(depth) if d > fill["wall_mm"] + h]
    text = ""
    if inside:
        snn = by_layer([fields.s[i] for i in inside], frame["build"])[0]
        i = int(snn.argmax())
        core["tension_across_layers_mpa"] = r(max(0.0, snn[i]), 3)
        core["at_mm"] = _pt(setup.mesh.nodes[inside[i]])
        text = (f"; in the core {core['tension_across_layers_mpa']:.3g} MPa across the layers, "
                f"its strength there NOT MEASURED")
        if frame["interlayer"] is not None:
            most = fill["fraction"] * frame["interlayer"][0]
            core["strength_across_at_most_mpa"] = r(most, 3)
            if snn[i] > most:
                text += (f" but at most {most:.3g} MPa ({fill['percent']:g} % of the layers' "
                         f"area bonds), which this is OVER")
    out["print"]["core"] = core
    return text


def mode_block(out, mdl, frame, yld):
    """The `print` block's material half, for `modal` and `buckling`."""
    out["print"] = layers.material_block(frame, yld)
    out["assumptions"] += frame["assumptions"]


def modal_answer(out, mdl, frame):
    mode_block(out, mdl, frame, None)
    out["print"]["weakest"] = "not asked: a frequency depends on stiffness, not strength"
    out["print"].update(governs=None, critical=None, governs_note=(
        "NOT MEASURED: a natural frequency has no stress until its amplitude is known, so no "
        "strength governs it"))
    out["summary"] += (f"; layers stacked along {out['print']['up']} ({frame['from']}), softest "
                       f"{out['print']['softest']}")
    _export_words(out, mdl, frame)


def buckling_answer(out, mdl, setup, frame, yld, constrained, h, mats, solver, factor,
                    solve_static):
    """What the layers do to a buckling answer: the modulus along the load, and the stress
    the loads make at the critical load (one more static solve on the same mesh) against
    the strengths, so whether the shape buckles before it parts or yields."""
    mode_block(out, mdl, frame, yld)
    block = out["print"]
    said = f"; layers stacked along {block['up']} ({frame['from']})"
    lines = [mdl.placing.unturned(b, setup.applied) for b, m in enumerate(mats) if m is frame["mat"]]
    angles = [layers.angle_deg(line, frame["build"]) for line in lines] \
        if fem.norm(setup.applied) > 0 else []
    if angles and max(angles) - min(angles) > 0.1:
        said += ", the load at a different angle to it in each body"
    elif angles:
        e, angle, how = layers.modulus_along(frame, lines[0])
        block["along_the_load"] = {"E_gpa": r(e), "angle_to_build_deg": r(angle, 1), "how": how}
        said += (f", the load {angle:.3g} deg from it, where the modulus is {e:.4g} GPa "
                 f"(along the layers {frame['mat']['E'][0]:g})")
    reader = None
    if factor:
        bb = mdl.bbox()
        away = max(CONSTRAINT_BAND * h, min(bb.XLength, bb.YLength, bb.ZLength))
        reader = Reader(mdl, setup.mesh, constrained, away,
                        printed_nodes(mdl, setup.mesh, mats, frame))
        try:
            got = at_critical(reader, solve_static(solver), frame, yld, factor)
        except (fem.Unavailable, NotMeasured) as exc:
            block["governs_note"] = f"NOT MEASURED: the stress at the critical load ({exc})"
            said += f"; whether it parts or yields first is {block['governs_note']}"
        else:
            block.update(got)
            said += "; " + got["says"]
            block["layer_at_critical"] = layer_at(
                *_as_printed(mdl, got["critical"]["at_mm"], mats, frame))
            said += ", " + layer_words(block["layer_at_critical"])
            said += f"; {got['not_judged']}" if "not_judged" in got else ""
            out["assumptions"].append(
                "the stress at the critical load is the stated load's, scaled by the factor, in "
                "the straight shape: bending as it bows adds tension this does not count")
    else:
        block["governs_note"] = "nothing buckles under these loads"
    out["summary"] += said
    _export_words(out, mdl, frame)
    return reader


def at_critical(reader, fields, frame, yld, factor):
    """What governs a shape that buckles at *factor* times its load."""
    scaled = [tuple(v * factor for v in s) for s in fields.s]
    got = reader.read(scaled, frame, yld, whole=True)
    judged = got["judged"]
    low = min((c for c in judged["criteria"] if c.get("safety_factor")),
              key=lambda c: c["safety_factor"], default=None)
    lacking = str(judged.get("governs_note", "")).startswith("NOT")
    lowest = r(factor * min(1.0, low["safety_factor"] if low else 1.0), 5)
    out = {"at_critical_load": judged["criteria"], "critical": got["critical"], "governs": None,
           "strength_over_stress_at_critical": low["safety_factor"] if low else None,
           "safety_factor": lowest,
           "safety_factor_was": "the load that buckles it, or that reaches a strength if that "
                                "is lower, over the stated load"}
    if low and low["safety_factor"] < 1:
        out["governs"] = low["criterion"]
        out["says"] = (f"{low['criterion']} governs, NOT buckling: at the critical load it is "
                       f"{low['stress_mpa']:.4g} MPa against {low['strength_mpa']:g}, reached at "
                       f"{100 * low['safety_factor']:.0f} % of that load")
    elif lacking:
        # a strength nobody gave may be reached before the shape buckles
        out["safety_factor"], out["safety_factor_at_most"] = None, lowest
        out["governs_note"] = judged["governs_note"]
        out["says"] = f"{judged['governs_note']}, so the safety factor is at most {lowest:.4g}"
    else:
        out["governs"] = "buckling"
        out["says"] = ("buckling governs: at the critical load every strength given still holds"
                       + (f" (nearest, {low['criterion']} at a safety factor of "
                          f"{low['safety_factor']:.3g})" if low else ""))
    if "not_judged" in judged:
        out["not_judged"] = judged["not_judged"]
    return out


# ── the same solve with each axis up ────────────────────────────────────────

def orientations_answer(out, frame, rows, columns, base):
    changed = layers.compare(rows, base) if "governs" in base else []
    out["orientations"] = rows
    if "governs" in base:
        out["orientations_that_change"] = changed
    out["summary"] += ". " + layers.orientation_words(rows, layers.label(frame["build"]),
                                                      columns, changed)
    if not all(row["complete"] for row in rows):
        out["warnings"].append("not every way up was solved in the time limit: "
                               + ", ".join(r_["up"] for r_ in rows if not r_["complete"])
                               + " (raise `time_limit_s`, or give a coarser `mesh_mm`)")
    out["assumptions"].append("each way up is its own solve on the same mesh, loads and supports "
                              "(opposite ways up stack the same layers, so they share one)")


def no_frame(out):
    """`orientations` asked with no layers to turn."""
    out["orientations"] = None
    out["summary"] += (". Orientations NOT MEASURED: they turn the layers, so they need "
                       "`print_frame` (`E_across_gpa` and the strengths across)")


STRESS_COLUMNS = ((SHORT[TENSION], "tension across MPa"), (SHORT[WITHIN], "within the layers MPa"),
                  (SHORT[SHEAR], "shear on them MPa"), (SHORT[PRESSED], "pressing them MPa"), ("max_displacement_mm", "displacement mm"),
                  ("safety_factor", "safety factor"), ("governs", "governs"))


def stress_row(reader, fields, frame, yld):
    got = reader.read(fields.s, frame, yld)
    judged = got["judged"]
    row = {"complete": True}
    row.update({SHORT[name]: figure(s) for name, s in got["spots"].items()})
    row["max_displacement_mm"] = r(max(math.dist(u, (0, 0, 0)) for u in fields.u), 6)
    row.update(governs=judged["governs"], safety_factor=judged["safety_factor"],
               angle_to_build_deg=got["critical"]["angle_to_build_deg"],
               at_mm=got["critical"]["at_mm"])
    if "governs_note" in judged:
        row["governs_note"] = judged["governs_note"]
    return row


# ── the closed forms ────────────────────────────────────────────────────────

def closed_frame(print_frame, table, section, E_gpa, poisson, poisson_source, source):
    """(the frame, the build direction as (along the member, across its width, along the
    load), the member's axes in the design) for `beam` and `buckle`."""
    from . import structural
    from .stress_inputs import stated
    body = section.get("body") if isinstance(section, dict) else None
    along, load = "x", "z"
    if body is not None:
        along = str(section.get("axis") or "").lower()
        load = str(section.get("load_along") or ("x" if along == "z" else "z")).lower()
        if along not in ("x", "y", "z") or load not in ("x", "y", "z") or along == load:
            raise ValueError("a section read from a body needs `axis` and `load_along`, two of "
                             "x, y and z")
    width = next(a for a in "xyz" if a not in (along, load))
    axes = [tuple(1.0 if "xyz".index(a) == i else 0.0 for i in range(3))
            for a in (along, width, load)]
    mat = {"E": stated(E_gpa, source, "E_gpa", "GPa"),
           "nu": None if poisson is None else (structural.number(poisson, "poisson"),)
           + stated(1, poisson_source or source, "poisson", "")[1:]}
    if mat["nu"] and not 0 <= mat["nu"][0] < 0.5:
        raise NotMeasured("`poisson` is a ratio from 0 to below 0.5")
    frame = layers.parse_print_frame(print_frame, mat, source, table,
                                     [body] if body else [], stands=body is not None)
    return frame, axes, body


def in_member(d, axes):
    return tuple(sum(p * q for p, q in zip(d, a)) for a in axes)


def closed_form(out, frame, axes, body, yld, solve, judge, orientations):
    """Put the layers on a closed-form answer. *solve(frame)* gives the answer for another
    way up, *judge(answer, build in the member's axes, frame)* its {criteria, governs, ...}
    and *out* is the analysed one."""
    e, angle, how = layers.modulus_along(frame, axes[0])
    build = in_member(frame["build"], axes)
    judged = judge(out, build, frame)
    out["inputs"]["E_gpa"] = frame["mat"]["E"][0]
    out["inputs"]["E_effective_gpa"] = r(e)
    if yld is not None and "max_bending_stress_mpa" in out:
        # the bending formula's own factor knows no layers: the layers' verdict replaces it
        alike = out["safety_factor"]
        out["safety_factor"] = judged["safety_factor"]
        out["safety_factor_if_alike"] = r(alike, 3)
        out["summary"] = out["summary"].replace(
            "; safety factor ", "; were it as strong across its layers as along them, safety "
                                "factor ", 1)
    out["print"] = {**layers.material_block(frame, yld),
                    "along_the_member": {"E_gpa": r(e), "angle_to_build_deg": r(angle, 1),
                                         "how": how},
                    **judged}
    out["assumptions"] += frame["assumptions"]
    out["assumptions"].append(f"the modulus used is the one along the member: {how}")
    out["summary"] += (f"; layers stacked along {layers.label(frame['build'])} ({frame['from']}), "
                       f"{angle:.3g} deg from the member, so E along it is {e:.4g} GPa: "
                       + judged["says"])
    names, said = estimate_words({**layers.figures(frame), "poisson": frame["mat"]["nu"]})
    out["estimates"] = names
    if names:
        out["assumptions"].append(said)
        out["summary"] += f"; the caller's own estimate also of {', '.join(names)}"
    if body is not None:
        shape = model.shape_of(model.get_body(body))
        side = export_side(shape, frame, [body])
        if side is not None:
            out["print"]["export"] = side
            if side["differs"]:
                out["summary"] += f"; {side['says']}"
    if not orientations:
        return
    rows = []
    figures = [k for k in ("deflection_mm", "euler_load_n") if k in out]
    for name, up in layers.UPS:
        try:
            turned = layers.oriented(frame, up)
            other = solve(turned)
            j = judge(other, in_member(up, axes), turned)
            rows.append({"up": name, "complete": True,
                         "E_gpa": r(layers.modulus_along(turned, axes[0])[0]),
                         **{k: other[k] for k in figures},
                         **{SHORT[c["criterion"]]: c["stress_mpa"] for c in j.get("criteria", ())},
                         "governs": j["governs"], "safety_factor": j["safety_factor"]})
        except NotMeasured as exc:
            rows.append({"up": name, "complete": False, "why": f"NOT MEASURED: {exc}"})
    columns = [("E_gpa", "E GPa"), *((k, {"deflection_mm": "deflection mm",
                                           "euler_load_n": "Euler load N"}[k]) for k in figures),
               ("safety_factor", "safety factor"), ("governs", "governs")]
    changed = layers.compare(rows, judged)
    out["orientations"], out["orientations_that_change"] = rows, changed
    out["summary"] += ". " + layers.orientation_words(rows, layers.label(frame["build"]),
                                                      columns, changed)
