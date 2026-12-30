"""Generative design: from connections and loads to several finished parts
(docs/design/GENERATIVE_DESIGN.md).

The design holds only what is GIVEN: the bodies the part has to connect (bosses,
bores' rings, mounting pads), the regions it must stay out of, and nothing of the
part itself. `generate` names where it is held and loaded, derives the room
material may fill, grows one candidate per combination of margin and volume,
measures each in every material, and answers with one table, a picture of the
candidates and a design file for each.

Every candidate is the design's own program with a `topology(...)` call added,
built in a kernel of its own (`study.py`), so the design and its file are not
touched. No model is called.

The shape hardly depends on the material (only on Poisson's ratio, weakly), so one
shape is grown per margin, volume and smallest feature, at the first material's ratio.
It is analysed once per distinct ratio; for another material of that ratio the
displacement is scaled by the moduli and the stress is the same (linear, isotropic,
loads as forces).
"""

from __future__ import annotations

import itertools
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import llm
import program_recipe
import study

#: The candidate body's name in the copy and in the file written for it.
BODY = "Generated"
VOLUMES = (0.08, 0.12, 0.2)
#: And beside the shapes sized for a material's strength, which are the light ones.
STIFFER = (0.07, 0.12)
#: The safety factor a shape is sized for when `limits` states none.
SAFETY = 2.0
#: The most of the free room a shape sized for strength may take.
SIZED_MOST = 0.5
#: A sized shape measured weaker than asked, or this much stronger, is grown once more.
OVER = 1.5
#: Shapes grown when the call gives no limit of its own; each is a solve.
MAX_SHAPES = 24
MAX_MATERIALS = 12
TIME_LIMIT = 2400.0
SOLVE_LIMIT = 600.0
MAX_SOLVE_LIMIT = 900.0          # the longest the harness waits for one (`llm.response_timeout`)
STRESS_LIMIT = 240.0
#: How far from the held and loaded faces the stress is read: `stress`'s own default
#: (one depth of the body) is farther than any point of a slim, branching shape.
AWAY_MM = 5.0
CELLS = 60_000
TRIANGLES = 14_000
#: The copy the stress is solved on: the same shape and answer (1 % in movement) in half
#: the time.
CHECK_TRIANGLES = 6_000
CHECK = "Generated check"
#: Candidates in the answer's picture.
PICTURES = 6
PICTURE_SIZE = (900, 675)
LOOK = ("#8c98a6", "plastic")
DIR = "generate"
#: Shapes solved side by side before the first of them is measured.
AT_ONCE = 6

MATERIAL_FIELDS = ("name", "E_gpa", "E_source", "poisson", "poisson_source", "density_g_cm3",
                   "density_source", "yield_mpa", "yield_source", "source", "process",
                   "min_feature_mm")
LIMIT_FIELDS = ("max_mass_g", "min_safety_factor", "max_displacement_mm")
PROCESSES = ("printed", "machined", "cast", "molded", "any")


class GenerateError(ValueError):
    """Why nothing can be generated, in words."""


# ─── what is asked ──────────────────────────────────────────────────────────

@dataclass
class Spec:
    keep: list
    avoid: list
    fixed: list
    loads: list
    space: str | None
    margins: list
    volumes: list
    materials: list
    limits: dict
    min_feature_mm: float | None
    cell_mm: float | None
    check: bool
    time_limit: float
    solve_limit: float
    stress_limit: float = STRESS_LIMIT
    mesh_mm: float | None = None
    clear_holes: bool = True
    cells: int = CELLS
    sized: bool = False


@dataclass
class Shape:
    """One grown geometry: everything but the material's arithmetic."""
    margin: float | None
    volume: float
    poisson: float                  # the one the shape is grown at
    min_feature: float | None
    ran: bool = False
    error: str = ""
    volume_mm3: float | None = None
    info: dict = field(default_factory=dict)
    stress: dict = field(default_factory=dict)      # poisson -> (answer, the E it was solved at)
    make: dict = field(default_factory=dict)      # process -> the `make` row
    picture: Path | None = None
    seconds: float = 0.0
    max_stress: float | None = None     # sized for this stress, `volume` being the most
    asked: float | None = None          # the stress asked, before a measured correction


@dataclass
class Alternative:
    number: int
    shape: Shape
    material: dict | None
    mass_g: float | None = None
    displacement_mm: float | None = None
    stress_mpa: float | None = None
    peak_mpa: float | None = None
    safety: float | None = None
    make: str = ""
    failed: list = field(default_factory=list)
    unmeasured: list = field(default_factory=list)
    guessed: list = field(default_factory=list)
    front: bool = False


def _number(value, name, lo=None, hi=None, positive=False) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)):
        raise GenerateError(f"`{name}` is a number (got {value!r})")
    if positive and value <= 0 or lo is not None and value < lo or hi is not None and value > hi:
        bound = "more than 0" if positive else f"between {lo:g} and {hi:g}" if hi is not None \
            else f"at least {lo:g}"
        raise GenerateError(f"`{name}` is {bound} (got {value:g})")
    return float(value)


def _names(value, name) -> list:
    if value in (None, "", []):
        return []
    out = [value] if isinstance(value, str) else value
    if not isinstance(out, list) or not all(isinstance(v, str) and v.strip() for v in out):
        raise GenerateError(f"`{name}` is a list of body names or \"Body:faces(...)\"")
    return [v.strip() for v in out]


def _list(value, default) -> list:
    if value in (None, []):
        return list(default)
    return list(value) if isinstance(value, list) else [value]


def _material(raw, n) -> dict:
    who = f"materials[{n}]"
    if not isinstance(raw, dict):
        raise GenerateError(f"{who} is an object: {', '.join(MATERIAL_FIELDS)}")
    extra = [k for k in raw if k not in MATERIAL_FIELDS]
    if extra:
        raise GenerateError(f"{who} has no field {extra[0]!r}; its fields are "
                            f"{', '.join(MATERIAL_FIELDS)}")
    out = dict(raw)
    out["name"] = str(raw.get("name") or f"material {n + 1}").strip()
    for key in ("E_gpa", "density_g_cm3", "yield_mpa", "min_feature_mm"):
        if raw.get(key) is not None:
            out[key] = _number(raw[key], f"{who}.{key}", positive=True)
    out["poisson"] = _number(raw.get("poisson", 0.3), f"{who}.poisson", 0.0, 0.49)
    if raw.get("process") is not None and raw["process"] not in PROCESSES:
        raise GenerateError(f"{who}.process is one of {', '.join(PROCESSES)}")
    return out


#: What the tool takes; the last three name the design and are read before it.
FIELDS = ("keep", "fixed", "loads", "avoid", "space", "volumes", "margins_mm", "materials",
          "limits", "min_feature_mm", "cell_mm", "check", "clear_holes", "mesh_mm", "cells",
          "stress_limit_s", "solve_limit_s", "time_limit_s", "design", "session", "assembly")


def spec_of(args: dict) -> Spec:
    extra = sorted(set(args) - set(FIELDS))
    if extra:
        raise GenerateError(f"there is no `{extra[0]}`; it takes {', '.join(FIELDS[:-3])}")
    loads = args.get("loads")
    loads = [loads] if isinstance(loads, dict) else loads
    if not loads:
        raise GenerateError("`loads` names no load: give [{\"at\": \"<body>\", "
                            "\"force_n\": [fx, fy, fz]}]")
    clean = []
    for n, load in enumerate(loads):
        force = load.get("force_n") if isinstance(load, dict) else None
        if not (isinstance(force, list) and len(force) == 3):
            raise GenerateError(f"loads[{n}] is {{\"at\": \"<body>\", \"force_n\": "
                                "[fx, fy, fz]}, the total force in newtons")
        at = _names(load.get("at"), f"loads[{n}].at")
        if not at:
            raise GenerateError(f"loads[{n}] names no region (`at`)")
        clean.append({"at": at, "force_n": [_number(f, f"loads[{n}].force_n") for f in force],
                      "case": str(load.get("case") or "")})
    fixed = _names(args.get("fixed"), "fixed")
    if not fixed:
        raise GenerateError("`fixed` names where the part is held: a body or "
                            "\"Body:faces(...)\"")
    keep = _names(args.get("keep"), "keep")
    if not keep:
        raise GenerateError("`keep` names the bodies the part is grown around (mounting pads, "
                            "bosses, the ring round a bore): draw them in the design and name "
                            "them here")
    if any(":" in n.split("(", 1)[0] for n in keep):
        raise GenerateError("`keep` names whole bodies, not faces of one")
    space = args.get("space") or None
    if space is not None and not isinstance(space, str):
        raise GenerateError("`space` is one body's name")
    avoid = _names(args.get("avoid"), "avoid")
    # what is held or loaded is part of the answer: its body is kept
    for name in fixed + [n for load in clean for n in load["at"]]:
        body = name.split("(", 1)[0].split(":", 1)[0].strip()
        if ":" not in name.split("(", 1)[0]:
            body = name
        if body not in keep and body not in avoid and body != space:
            keep.append(body)
    margins = _list(args.get("margins_mm"), [None])
    margins = [None if m is None else _number(m, "margins_mm", lo=0.0) for m in margins]
    materials = [_material(m, n) for n, m in enumerate(_list(args.get("materials"), []))]
    if len(materials) > MAX_MATERIALS:
        raise GenerateError(f"at most {MAX_MATERIALS} materials in one call")
    names = [m["name"] for m in materials]
    if len(set(names)) != len(names):
        raise GenerateError("two materials have the same `name`")
    limits = args.get("limits") or {}
    if not isinstance(limits, dict) or set(limits) - set(LIMIT_FIELDS):
        raise GenerateError(f"`limits` is an object of {', '.join(LIMIT_FIELDS)}")
    limits = {k: _number(v, f"limits.{k}", positive=True) for k, v in limits.items()}
    given = _list(args.get("volumes"), [])
    sized = (args.get("check", True) is not False and any(m.get("yield_mpa") for m in materials)
             and (not given or "min_safety_factor" in limits))
    volumes = [_number(v, "volumes", 0.02, 0.9)
               for v in given or (STIFFER if sized else VOLUMES)]
    opt = lambda k: (None if args.get(k) is None else _number(args[k], k, positive=True))
    solve_limit = opt("solve_limit_s") or SOLVE_LIMIT
    if solve_limit > MAX_SOLVE_LIMIT:
        raise GenerateError(f"`solve_limit_s` is at most {MAX_SOLVE_LIMIT:g}")
    return Spec(keep=keep, avoid=avoid, fixed=fixed, loads=clean,
                space=space, margins=[None] if space else margins,
                volumes=list(dict.fromkeys(volumes)), materials=materials, limits=limits,
                min_feature_mm=opt("min_feature_mm"), cell_mm=opt("cell_mm"),
                check=args.get("check", True) is not False,
                time_limit=opt("time_limit_s") or TIME_LIMIT,
                solve_limit=solve_limit, stress_limit=opt("stress_limit_s") or STRESS_LIMIT,
                mesh_mm=opt("mesh_mm"), cells=int(opt("cells") or CELLS),
                sized=sized, clear_holes=args.get("clear_holes", True) is not False)


#: Materials whose Poisson's ratios differ by no more than this share one stress solve
#: (0.33 against 0.38: 2 % in stress, 0.5 % in movement).
NEAR_POISSON = 0.08


def _solved(shape: Shape, ratio: float):
    """(answer, E it was solved at) of the solve nearest *ratio*, or None."""
    near = min(shape.stress, key=lambda r: abs(r - ratio), default=None)
    return None if near is None or abs(near - ratio) > NEAR_POISSON else shape.stress[near]


def _mine(spec: Spec, shape: Shape) -> list[dict]:
    """The materials a shape was grown for."""
    return [m for m in spec.materials
            if m.get("min_feature_mm", spec.min_feature_mm) == shape.min_feature
            and (shape.asked is None or allowed(spec, m) == shape.asked)]


def allowed(spec: Spec, material: dict) -> float | None:
    """The stress a shape in this material is sized for."""
    if not spec.sized or not material.get("yield_mpa"):
        return None
    return round(material["yield_mpa"] / spec.limits.get("min_safety_factor", SAFETY), 4)


def shapes_of(spec: Spec) -> list[Shape]:
    """Every geometry to grow. Materials that share a smallest feature share theirs."""
    features = list(dict.fromkeys(m.get("min_feature_mm", spec.min_feature_mm)
                                  for m in spec.materials)) or [spec.min_feature_mm]
    ratio = {f: next((m["poisson"] for m in spec.materials
                      if m.get("min_feature_mm", spec.min_feature_mm) == f), 0.3)
             for f in features}
    out = [Shape(margin, volume, ratio[feature], feature)
           for feature, margin, volume
           in itertools.product(features, spec.margins, spec.volumes)]
    strengths = {}
    for m in spec.materials:
        if allowed(spec, m):
            strengths.setdefault((m.get("min_feature_mm", spec.min_feature_mm),
                                  allowed(spec, m)), m["poisson"])
    out = [Shape(margin, max(SIZED_MOST, *spec.volumes), nu, feature, max_stress=stress,
                 asked=stress)
           for ((feature, stress), nu), margin
           in itertools.product(strengths.items(), spec.margins)] + out
    if len(out) > MAX_SHAPES:
        raise GenerateError(f"that is {len(out)} shapes to grow, more than {MAX_SHAPES}: give "
                            "fewer volumes, margins or smallest features")
    return out


# ─── the program a candidate is ─────────────────────────────────────────────

def call_of(spec: Spec, shape: Shape) -> dict:
    """The arguments of the `topology(...)` call that grows a shape, bodies by name."""
    out = {"space": spec.space, "keep": spec.keep, "avoid": spec.avoid or None,
           "fixed": spec.fixed,
           "loads": [{"at": l["at"], "force_n": l["force_n"],
                      **({"case": l["case"]} if l["case"] else {})} for l in spec.loads],
           "volume": shape.volume, "max_stress_mpa": shape.max_stress,
           "poisson": shape.poisson, "min_feature_mm": shape.min_feature,
           "cell_mm": spec.cell_mm, "margin_mm": shape.margin, "cells": spec.cells,
           "time_limit_s": spec.solve_limit, "beyond_keep": True,
           "clear_holes": spec.clear_holes or None}
    return {k: v for k, v in out.items() if v is not None}


def snippet(spec: Spec, shape: Shape, check: bool = False) -> str:
    """The program lines that make a shape; with *check*, the coarser copy as well."""
    args = ", ".join(f"{k}={v!r}" for k, v in call_of(spec, shape).items())
    out = (f"_grow = dict({args})\n"
           f"add_body({BODY!r}, topology(triangles={TRIANGLES}, **_grow))\n"
           f"paint({BODY!r}, {LOOK[0]!r}, {LOOK[1]!r})\n")
    if check:
        out = f"add_body({CHECK!r}, topology(triangles={CHECK_TRIANGLES}, **_grow))\n".join(
            out.split("add_body(", 1)[:1] + ["add_body(" + out.split("add_body(", 1)[1]])
    return out


def _bodies_given(spec: Spec) -> list[str]:
    """The bodies that stand for the problem, not for the part."""
    names = spec.keep + spec.avoid + ([spec.space] if spec.space else [])
    return list(dict.fromkeys(n for n in names if ":" not in n.split("(", 1)[0]))


def fill_words(shape: Shape) -> str:
    """How much of the free room it takes, and whether that was chosen for strength."""
    if shape.max_stress is None:
        return f"{100 * shape.volume:.0f} %"
    share = shape.info.get("free_share")
    return ("sized for strength" if share is None else f"{100 * share:.1f} %, sized for strength")


def file_text(code: str, spec: Spec, alt: Alternative) -> str:
    """The alternative as a design file of its own."""
    shape, material = alt.shape, alt.material
    head = (f"# Generated part, alternative {alt.number}: {fill_words(shape)}"
            + (f", {material['name']}" if material else "") + ".\n")
    gone = "".join(f"remove_body({n!r})\n" for n in _bodies_given(spec))
    return (head + code.rstrip() + "\n\n" + snippet(spec, shape) + gone)


# ─── measuring ──────────────────────────────────────────────────────────────

def _on(names: list) -> list:
    return [f"faces(on={json.dumps(n)})" for n in names]


def stress_args(spec: Spec, material: dict, case: str | None = None) -> dict:
    out = {"body": CHECK, "fixed": _on(spec.fixed),
           "loads": [{"faces": _on(l["at"]), "force_n": l["force_n"]} for l in spec.loads
                     if case is None or l["case"] == case],
           "poisson": material["poisson"], "time_limit_s": spec.stress_limit,
           "away_mm": AWAY_MM}
    if spec.mesh_mm:
        out["mesh_mm"] = spec.mesh_mm
    for key in ("E_gpa", "E_source", "poisson_source", "source"):
        if material.get(key) is not None:
            out[key] = material[key]
    return out


def _processes(spec: Spec) -> list[str]:
    return list(dict.fromkeys(m["process"] for m in spec.materials
                              if m.get("process") in ("machined", "cast", "molded")))


def _stress(spec: Spec, material: dict, case: str, measure) -> dict:
    """The stress answer of one load case, NOT MEASURED when it cannot be trusted."""
    try:
        answer = measure("stress", **stress_args(spec, material, case))
    except llm.PipelineCancelled:
        raise
    except Exception as exc:        # noqa: BLE001 — that cell is NOT MEASURED
        answer = {"measured": False, "summary": f"could not measure: {exc}"}
    unbalanced = next((w for w in answer.get("warnings") or []
                       if w.startswith("the reaction does not")), None)
    if unbalanced:
        answer = {"measured": False, "summary": "NOT MEASURED: " + unbalanced}
    return answer


def _worst(answers: list[dict]) -> dict:
    """The load cases as one: the largest of each figure. One that was not measured
    leaves the whole NOT MEASURED."""
    bad = next((a for a in answers if not a.get("measured")), None)
    if bad is not None:
        return bad
    out = {"measured": True}
    for key in ("max_displacement_mm", "von_mises_under_mpa"):
        values = [a.get(key) for a in answers]
        out[key] = None if None in values else max(values)
    out["peak_mpa"] = max(((a.get("peak_away_from_constraints") or {}).get("von_mises_mpa") or 0
                           for a in answers), default=0) or None
    return out


def measure_shape(spec: Spec, shape: Shape, state: dict, measure, render, picture: Path) -> None:
    """Everything about one built candidate that its shape decides."""
    body = next((b for b in (state or {}).get("bodies") or [] if b.get("name") == BODY), None)
    if body is None:
        shape.error = "no candidate body was made"
        return
    if body.get("volume_cm3") is not None:
        shape.volume_mm3 = 1000.0 * body["volume_cm3"]
    shape.info = measure("topology_last") or {}
    for material in _mine(spec, shape):
        ratio = material["poisson"]
        if not spec.check or not material.get("E_gpa") or _solved(shape, ratio):
            continue
        answer = _worst([_stress(spec, material, case, measure)
                         for case in dict.fromkeys(l["case"] for l in spec.loads)])
        shape.stress[ratio] = (answer, material["E_gpa"])
    for process in _processes(spec):
        try:
            answer = measure("make", body=BODY, process=process)
            shape.make[process] = next(iter(answer.get("bodies") or []), answer)
        except llm.PipelineCancelled:
            raise
        except Exception as exc:        # noqa: BLE001
            shape.make[process] = {"measured": False, "why": str(exc)}
    try:
        if render(picture):
            shape.picture = picture
    except llm.PipelineCancelled:
        raise
    except Exception:                   # noqa: BLE001 — a picture is not a result
        pass


# ─── the alternatives ───────────────────────────────────────────────────────

def _make_words(row: dict, process: str) -> str:
    if not row or row.get("measured") is False:
        return "not measured"
    bits = []
    if row.get("undercut_mm2") is not None:
        bits.append(f"undercut {row['undercut_mm2']:.0f} mm2")
    if row.get("unreachable_mm2") is not None:
        bits.append(f"unreachable {row['unreachable_mm2']:.0f} mm2")
    if row.get("sharp_inside_corners") is not None:
        bits.append(f"{row['sharp_inside_corners']} sharp inside corners")
    return ", ".join(bits) or process


def evaluate(alt: Alternative, spec: Spec) -> None:
    """The figures of one material on one shape, and the limits they meet."""
    shape, material = alt.shape, alt.material or {}
    if material.get("density_g_cm3") and shape.volume_mm3 is not None:
        alt.mass_g = shape.volume_mm3 / 1000.0 * material["density_g_cm3"]
    got, solved_at = _solved(shape, material.get("poisson", 0.3)) or ({}, None)
    if got.get("measured") and material.get("E_gpa"):
        alt.displacement_mm = got["max_displacement_mm"] * solved_at / material["E_gpa"]
        alt.stress_mpa, alt.peak_mpa = got.get("von_mises_under_mpa"), got.get("peak_mpa")
        if alt.stress_mpa and material.get("yield_mpa"):
            alt.safety = material["yield_mpa"] / alt.stress_mpa
    if got.get("measured") and material.get("E_gpa") and alt.stress_mpa is None:
        alt.unmeasured.append("stress")
    process = material.get("process")
    if process in shape.make:
        alt.make = _make_words(shape.make[process], process)
    pieces = shape.info.get("pieces")
    if pieces and (pieces > 1 or shape.info.get("unjoined_keeps")):
        alt.failed.append(f"in {pieces} pieces")
    if shape.info.get("not_trimmed"):
        alt.failed.append("not trimmed by " + ", ".join(shape.info["not_trimmed"]))
    if spec.check and material.get("E_gpa") and alt.displacement_mm is None:
        alt.unmeasured.append("stress")
    for figure in ("E_gpa", "density_g_cm3", "yield_mpa"):
        source = str(material.get(figure.split("_")[0] + "_source")
                     or material.get("source") or "guess")
        if material.get(figure) is not None and source.startswith("guess"):
            alt.guessed.append(figure)
    if shape.info.get("stopped") == "time":
        alt.unmeasured.append("unfinished solve (`solve_limit_s`)")
    for key, value, worse, label in (
            ("max_mass_g", alt.mass_g, lambda v, l: v > l, "mass"),
            ("min_safety_factor", alt.safety, lambda v, l: v < l, "safety factor"),
            ("max_displacement_mm", alt.displacement_mm, lambda v, l: v > l, "displacement")):
        if key not in spec.limits:
            continue
        if value is None:
            alt.unmeasured.append(label)
        elif worse(value, spec.limits[key]):
            alt.failed.append(f"{label} {value:.3g} (limit {spec.limits[key]:g})")


def alternatives_of(spec: Spec, shapes: list[Shape]) -> list[Alternative]:
    out: list[Alternative] = []
    for shape in shapes:
        if not shape.ran or shape.error:
            continue
        for material in _mine(spec, shape) or [None]:
            alt = Alternative(len(out) + 1, shape, material)
            evaluate(alt, spec)
            out.append(alt)
    mark_front(out)
    return out


def _pair(alt: Alternative):
    """(what it weighs, how much it gives), both to be small: mass and displacement
    with materials, else volume and compliance. None when one is not measured."""
    if alt.material is not None:
        pair = (alt.mass_g, alt.displacement_mm)
    else:
        share = alt.shape.info.get("stiffness_vs_full_space")
        pair = (alt.shape.volume_mm3, 1.0 / share if share else None)
    return None if None in pair else pair


def mark_front(alts: list[Alternative]) -> None:
    """Mark those no other is both lighter and stiffer than (of those that fail no limit)."""
    rows = [(a, _pair(a)) for a in alts if not a.failed]
    rows = [(a, p) for a, p in rows if p is not None]
    for alt, (w, d) in rows:
        alt.front = not any(o.number != alt.number and ow <= w and od <= d and (ow < w or od < d)
                            for o, (ow, od) in rows)


def ranked(alts: list[Alternative]) -> list[Alternative]:
    """Those that fail nothing first, then the unbeaten, then the lightest."""
    def key(a):
        weight = a.mass_g if a.mass_g is not None else (a.shape.volume_mm3 or math.inf)
        return (bool(a.failed), bool(a.unmeasured), not a.front, weight, a.number)
    return sorted(alts, key=key)


# ─── the answer ─────────────────────────────────────────────────────────────

def _f(value, form="{:.3g}") -> str:
    return "-" if value is None else form.format(value)


def table(alts: list[Alternative], shapes: list[Shape], spec: Spec, seconds: float,
          files: dict) -> str:
    lines = [f"Generated {len(alts)} alternative(s) from {sum(s.ran and not s.error for s in shapes)} "
             f"shape(s). The design is unchanged. * = none here is both lighter and stiffer.",
             "# | material | fill | margin mm | mass g | max move mm | stress MPa | local peak MPa | "
             "safety | "
             "make | limits"]
    for a in ranked(alts):
        s = a.shape
        verdict = ("FAILS " + "; ".join(a.failed) if a.failed else
                   "NOT MEASURED " + "; ".join(a.unmeasured) if a.unmeasured else
                   "meets all" if spec.limits else "-")
        if a.guessed:
            verdict += f" (on your estimate of {', '.join(a.guessed)})"
        lines.append(" | ".join([
            f"{a.number}{'*' if a.front else ''}",
            a.material["name"] if a.material else "-", fill_words(s),
            "given space" if spec.space else _f(s.margin) if s.margin is not None else "auto",
            _f(a.mass_g) if a.material else f"({_f(s.volume_mm3, '{:.0f}')} mm3)",
            _f(a.displacement_mm), _f(a.stress_mpa), _f(a.peak_mpa), _f(a.safety, "{:.2f}"), a.make or "-",
            verdict]))
    failed: dict = {}
    for shape in shapes:
        if shape.ran and shape.error:
            failed.setdefault(" ".join(shape.error.split()), []).append(fill_words(shape))
    lines += [f"fill {', '.join(fills)}: not made: {error}" for error, fills in failed.items()]
    why = dict.fromkeys(got.get("summary") for s in shapes for got, _ in s.stress.values()
                        if not got.get("measured"))
    lines += [f"stress NOT MEASURED: {w}" for w in why if w]
    left = [s for s in shapes if not s.ran]
    if left:
        lines.append(f"NOT RUN ({len(left)} shape(s), by the time limit; `time_limit_s` raises it)")
    if not spec.materials:
        lines.append("No `materials` given, so no mass, stress or displacement: give each a name, "
                     "E_gpa, density_g_cm3, yield_mpa and their sources.")
    for m in spec.materials:
        lacks = [k for k in ("E_gpa", "density_g_cm3", "yield_mpa") if not m.get(k)]
        if lacks:
            without = {"E_gpa": "stress and displacement", "density_g_cm3": "mass",
                       "yield_mpa": "safety factor, and no part sized for strength"}
            lines.append(f"{m['name']} states no {', '.join(lacks)}: no "
                         + ", no ".join(without[k] for k in lacks) + ".")
    if any(a.stress_mpa is not None for a in alts):
        lines.append("Stress: 99.9 % of the material is under it, in the worst load case; safety is "
                     "yield over it. The local peak (5 mm or more from the held and loaded faces) is "
                     "at a crease or a sliver of the mesh and moves with the mesh: a brittle part, or "
                     "one loaded many times, is judged on it, with a finer `simulate stress`. "
                     "Buckling, fatigue and a printed part's layers are not in these figures: run "
                     "`simulate` on the one you take.")
    if files:
        shown = ", ".join(f"{n}: {p}" for n, p in sorted(files.items()))
        lines.append(f"Each alternative is a design file ({shown}). To take one, copy it into "
                     "`parts/` and `build` it, then `export` it.")
    lines.append(f"{seconds:.0f} s.")
    return "\n".join(lines)


def contact_sheet(shapes: list[Shape], alts: list[Alternative], path: Path) -> Path | None:
    """One picture of the best few shapes, numbered as the table is."""
    seen, picked = set(), []
    for alt in ranked(alts):
        if id(alt.shape) not in seen and alt.shape.picture:
            seen.add(id(alt.shape))
            picked.append(alt)
    picked = picked[:PICTURES]
    if not picked:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return picked[0].shape.picture
    tiles = [Image.open(a.shape.picture).convert("RGB") for a in picked]
    w, h = tiles[0].size
    cols = min(3, len(tiles))
    sheet = Image.new("RGB", (cols * w, math.ceil(len(tiles) / cols) * h), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(max(12, h // 32))
    for n, (alt, tile) in enumerate(zip(picked, tiles)):
        x, y = (n % cols) * w, (n // cols) * h
        sheet.paste(tile, (x, y))
        same = [a.number for a in alts if id(a.shape) == id(alt.shape)]
        draw.text((x + 14, y + 10), f"#{', #'.join(map(str, same))}   "
                  + (f"{alt.mass_g:.0f} g {alt.material['name']}, " if alt.mass_g else "")
                  + fill_words(alt.shape), fill="black", font=font)
    sheet.save(path)
    return path


# ─── the tool ───────────────────────────────────────────────────────────────

def _render(path: Path) -> bool:
    """A studio photo of the candidate alone (`kernel/athena_kernel/visual.py`)."""
    folder = path.parent / "frames"
    folder.mkdir(exist_ok=True)
    reply = llm.send_request_to_fusion("visual", what="photo", folder=str(folder), timeout=120,
                                       options={"bodies": [BODY], "size": list(PICTURE_SIZE),
                                                "view": [-38, 24], "captions": False})
    frames = (reply.get("visual") or {}).get("frames") or []
    if frames:
        Path(frames[0]).replace(path)
    return path.exists()


def _again(spec: Spec, shape: Shape) -> Shape | None:
    """The shape to grow instead of one sized for strength that measured too weak, or far
    stronger than asked: the stress it is sized for, corrected by what was measured."""
    got = next((a.get("von_mises_under_mpa") for a, _ in shape.stress.values()
                if a.get("measured")), None)
    if shape.asked is None or shape.max_stress != shape.asked or not got or shape.error:
        return None
    thinnest = (shape.info.get("estimated_peak_mpa") or 0) < 0.9 * shape.max_stress
    ratio = shape.asked / got               # above 1: stronger than asked
    if 1 <= ratio <= OVER or ratio > OVER and thinnest:
        return None
    if thinnest:        # the grid's estimate was not what set the size: from where it is
        ratio *= shape.info["estimated_peak_mpa"] / shape.max_stress
    return Shape(shape.margin, shape.volume, shape.poisson, shape.min_feature,
                 max_stress=round(shape.max_stress * min(3.0, max(0.2, 0.93 * ratio)), 4),
                 asked=shape.asked)


def run(entries: list, plan: dict | None, material: str, spec: Spec, shapes: list[Shape],
        folder: Path, *, measure, build=None, render=_render, clock=time.monotonic) -> None:
    """Grow and measure every shape. A shape not reached inside the time limit did not run."""
    build = build or study.built
    at = next(i for i in range(len(entries) - 1, -1, -1)
              if program_recipe.is_program(entries[i]))
    code = str(entries[at]["args"]["code"])
    began = clock()

    def with_code(more: str) -> list:
        mine = [dict(e) for e in entries]
        mine[at] = {**mine[at], "args": {**mine[at]["args"], "code": code.rstrip() + "\n\n" + more}}
        return mine

    def grow(n: int, shape: Shape) -> None:
        started = clock()
        shape.ran = True
        try:
            with build(with_code(snippet(spec, shape, spec.check)), plan, material,
                       {}) as (error, state):
                if error:
                    shape.error = str(error)
                else:
                    measure_shape(spec, shape, state, measure, render,
                                  folder / f"shape-{n + 1}.png")
        except llm.PipelineCancelled:
            raise
        except Exception as exc:        # noqa: BLE001 — one shape's failure is its line
            shape.error = f"could not be built or measured: {exc}"
        shape.seconds = clock() - started

    def ahead(some: list[Shape]) -> None:
        """Solve these side by side; each program then finds its own done."""
        if len(some) < 2:
            return
        llm.note_progress(f"generate: growing {len(some)} shapes", 0, len(shapes))
        try:
            with build(with_code(""), plan, material, {}) as (error, _):
                if not error:
                    measure("topology_ahead", runs=[call_of(spec, s) for s in some])
        except llm.PipelineCancelled:
            raise
        except Exception:               # noqa: BLE001 — each is then solved where it is made
            pass

    with study._lock:
        for first in range(0, len(shapes), AT_ONCE):
            some = range(first, min(first + AT_ONCE, len(shapes)))
            if first and clock() - began >= spec.time_limit:
                break
            ahead([shapes[n] for n in some])
            for n in some:
                llm.raise_if_cancelled()
                if n and clock() - began >= spec.time_limit:
                    break
                llm.note_progress(f"generate: shape {n + 1} of {len(shapes)}", n, len(shapes))
                grow(n, shapes[n])
                other = _again(spec, shapes[n])
                if other is not None and clock() - began < spec.time_limit:
                    first_picture = shapes[n].picture
                    kept = first_picture.read_bytes() if first_picture else None
                    grow(n, other)
                    if not other.error and _better(shapes[n], other):
                        shapes[n] = other
                    elif kept:
                        first_picture.write_bytes(kept)


def _better(one: Shape, other: Shape) -> bool:
    """Whether the regrown shape is the one to keep: strong enough and the lighter, or else
    the stronger."""
    def of(shape):
        got = next((a.get("von_mises_under_mpa") for a, _ in shape.stress.values()
                    if a.get("measured")), None)
        whole = (shape.info.get("pieces") or 1) == 1
        return got if whole else None
    a, b = of(one), of(other)
    if a is None or b is None:
        return b is not None
    if max(a, b) <= one.asked:
        return (other.volume_mm3 or 0) < (one.volume_mm3 or 0)
    return b < a


def handle(run_, args: dict, *, measure) -> tuple[str, bool]:
    """The `generate` tool for one agent run (`one_agent._Run`)."""
    try:
        spec = spec_of(args)
        shapes = shapes_of(spec)
        entries, code, note = study._source(run_)
        if any(b.get("name") == BODY for b in (run_.ctx.state or {}).get("bodies") or []):
            raise GenerateError(f"the design already has a body {BODY!r}; generate from the "
                                "design that holds only the connections, or rename it")
    except (GenerateError, study.StudyError) as exc:
        return f"Nothing generated: {exc}.", True
    name = run_.file.ref.slug if run_.file is not None else "scratch"
    root = run_.file.ref.project if run_.file is not None else None
    folder = (root / "build" / DIR / name) if root is not None \
        else Path(llm.LOG_DIR) / DIR / f"{int(time.time())}"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("shape-*.png"):
        old.unlink()
    began = time.monotonic()
    run(entries, run_.ctx.plan, "", spec, shapes, folder, measure=measure)
    alts = alternatives_of(spec, shapes)
    files = {}
    if alts:
        for old in folder.glob("alternative-*.py"):
            old.unlink()
    for alt in alts:
        path = folder / f"alternative-{alt.number}.py"
        path.write_text(file_text(code, spec, alt), encoding="utf-8")
        files[alt.number] = path.relative_to(root).as_posix() if root else str(path)
    text = note + table(alts, shapes, spec, time.monotonic() - began, files)
    (folder / "table.md").write_text(text + "\n", encoding="utf-8")
    sheet = contact_sheet(shapes, alts, folder / "candidates.png")
    if sheet is not None:
        run_.picture = str(sheet)
    return text, not alts
