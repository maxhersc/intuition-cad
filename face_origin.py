"""Which action of the recipe made a face the user picked.

The user clicks a face; the kernel describes it (`faces.py`: kind, centroid, box,
radius, axis, concave). The recipe (`PipelineContext.recipe`) is every catalog
action the build ran, with its slots. An action's slots say where it put things
and how big they are, so each action can PREDICT the faces it makes, and a picked
face is the one the prediction matches. This module is that comparison, and
nothing else: no model, no CAD, pure arithmetic over two dicts.

WHY IT EXISTS (CANVAS.md, "What was measured"): the lead read a picked hole and
still wrote "the hole diameter" for both holes of a bracket, because the two holes
are ONE action with ONE diameter and a model has nothing to attach "this one" to.
Which action made a face is a fact the harness can compute, so it is computed and
shown, rather than left for a model to infer from coordinates.

NOTHING IS GUESSED. An action claims a face only when its prediction matches the
face's kind, direction, position AND size within `TOL_MM`. A face that no action
claims (a fillet that rounded a flat's edges, a face a later join merged into a
bigger one) gets no origin; a face two actions claim is reported as such and is
never called "made by" either (`made_by` returns None). A wrong "action 3 made
this" sends the lead to change the wrong feature, which is worse than saying
nothing.

Covered: `hole` (every centre of `more_centers_mm`), `extrude_rectangle` (block,
or the walls of a `cut`, and rounded corners), `cut_pocket` (floor and walls),
`fillet_edges` and `chamfer_edges` (by radius or width). Everything else makes
faces this module does not predict, and so claims none.

2026-12-09: faces were picked in the Mac app and read by the pipeline's lead;
both are gone (MCP_ONLY.md, PIPELINE_REMOVAL.md). `rewind`'s `split` still
reads this.
"""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field

#: How far a face may sit from the position and size an action predicts, in mm.
#: The kernel rounds every figure to 0.001, so this is generous for rounding and
#: far smaller than any feature a person tells apart.
TOL_MM = 0.05

_COS = 0.98     # a unit vector "along" an axis, as `faces.py` reads one
_COS_45 = 0.707


@dataclass
class Origin:
    """One recipe action that predicts a face."""

    #: The action's number in `rewind_edit.numbered` (1-based).
    entry: int
    action: str
    #: What part of the action the face is: "hole at (25, 0)", "top of the block".
    part: str
    #: How many faces of this kind the action made, where that is known (a hole
    #: with three centres made three holes), else 0.
    of: int = 0
    #: Which of them this is, 1-based, in the order the action lists them.
    nth: int = 0
    #: The action's other members, as the action states them, e.g. the other
    #: centres of a multi-centre hole. Empty when it made only this one.
    others: list[str] = field(default_factory=list)
    #: Can a `rewind` split this face out of the action to change it alone?
    splittable: bool = False
    #: The action's body at the time (its name in the recipe).
    body: str = ""

    def line(self) -> str:
        """The origin as one clause for the lead: number, action, and the part."""
        text = f"action {self.entry} [{self.action}] made this face ({self.part})"
        if self.of > 1:
            text += (f"; that one action made {self.of} like it"
                     + (f" ({'; '.join(self.others)})" if self.others else "")
                     + ", so a change to its number changes all of them"
                     + (" unless it is split" if self.splittable else ""))
        return text


# ── reading the recipe ──────────────────────────────────────────────────────

def _num(value, params: dict | None) -> float | None:
    """A slot's number: a number, a numeric string, or arithmetic over the
    plan's parameters. None for anything else, which makes the action claim
    nothing rather than guess."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    if not params:
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    def walk(node):
        if isinstance(node, ast.Constant):
            v = node.value
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        if isinstance(node, ast.Name):
            v = params.get(node.id)
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = walk(node.operand)
            return None if v is None else (-v if isinstance(node.op, ast.USub) else v)
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = walk(node.left), walk(node.right)
            if a is None or b is None:
                return None
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            return None if b == 0 else a / b
        return None

    value = walk(tree.body)
    return value if value is not None and math.isfinite(value) else None


def parameter_table(plan: dict | None, recipe: list[dict] | None = None) -> dict:
    """name -> mm for the plan's parameters, for `_num` to evaluate over."""
    table: dict = {}
    for p in (plan or {}).get("parameters") or []:
        if isinstance(p, dict) and isinstance(p.get("name"), str):
            v = p.get("value_mm")
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                table[p["name"]] = float(v)
    return table


def _centres(args: dict, params: dict | None) -> list[tuple[float, float]] | None:
    """A `hole`'s centres in the order it cuts them, or None when unreadable."""
    x, y = _num(args.get("center_x_mm"), params), _num(args.get("center_y_mm"), params)
    if x is None or y is None:
        return None
    out = [(x, y)]
    more = args.get("more_centers_mm")
    if more in (None, "", []):
        return out
    raw = more if isinstance(more, (list, tuple)) else str(more).split(",")
    values = [_num(v, params) for v in raw if str(v).strip() != ""]
    if any(v is None for v in values) or len(values) % 2:
        return None
    return out + list(zip(values[0::2], values[1::2]))


def _g(value: float) -> str:
    return "0" if abs(value) < 0.005 else f"{value:g}" if abs(value - round(value, 2)) < 1e-9 \
        else f"{value:.2f}".rstrip("0").rstrip(".")


def _at(x: float, y: float) -> str:
    return f"({_g(x)}, {_g(y)})"


def _near(a: float, b: float, tol: float = TOL_MM) -> bool:
    return abs(a - b) <= tol


def _along(vec, axis: int) -> bool:
    return bool(vec) and abs(vec[axis]) >= _COS


def _final_name(name: str, after: int, recipe: list[dict]) -> str:
    """What *name* is called once every later `combine` has run.

    A body consumed by a `combine` is its target afterwards, and a `result_name`
    renames the survivor: the faces of the tool body's actions are on the
    target in the mesh.
    """
    for entry in recipe[after + 1:]:
        if entry.get("action") != "combine":
            continue
        a = entry.get("args") or {}
        target, tool = str(a.get("target_body") or ""), str(a.get("tool_body") or "")
        survivor = str(a.get("result_name") or "") or target
        if name == tool and a.get("operation") in (None, "join", "cut"):
            name = survivor
        elif name == target and survivor != target:
            name = survivor
    return name


# ── what each action predicts ───────────────────────────────────────────────
# Each takes the entry's args and the face, and returns a part description when
# the face is one this action makes, else None.

def _hole(args, face, params):
    if face.get("kind") != "cylinder" or face.get("concave") is not True \
            or not _along(face.get("axis"), 2):
        return None
    dia = _num(args.get("dia_mm"), params)
    centres = _centres(args, params)
    point = face.get("axis_point_mm") or face.get("centroid_mm")
    radius = face.get("radius_mm")
    if dia is None or centres is None or not point or radius is None:
        return None
    if not _near(radius, dia / 2.0):
        return None
    for i, (x, y) in enumerate(centres):
        if _near(point[0], x) and _near(point[1], y):
            return {"part": f"the Ø{_g(dia)} hole at {_at(x, y)}",
                    "of": len(centres), "nth": i + 1,
                    "others": [f"Ø{_g(dia)} at {_at(cx, cy)}"
                               for j, (cx, cy) in enumerate(centres) if j != i],
                    "splittable": len(centres) > 1}
    return None


def _spans(face):
    b = face.get("bbox_mm")
    return None if not b else ((b[0], b[3]), (b[1], b[4]), (b[2], b[5]))


def _rect(args, params):
    """x0, x1, y0, y1, z0, z1, r of an `extrude_rectangle`, or None."""
    n = {k: _num(args.get(k), params) for k in
         ("length_mm", "width_mm", "height_mm")}
    if any(v is None for v in n.values()):
        return None
    r = _num(args.get("corner_r_mm", 0.0), params)
    base = _num(args.get("base_z_mm", 0.0), params)
    cx = _num(args.get("center_x_mm", 0.0), params)
    cy = _num(args.get("center_y_mm", 0.0), params)
    if None in (r, base, cx, cy):
        return None
    return (cx - n["length_mm"] / 2, cx + n["length_mm"] / 2,
            cy - n["width_mm"] / 2, cy + n["width_mm"] / 2,
            base, base + n["height_mm"], r)


def _extrude_rectangle(args, face, params):
    box = _rect(args, params)
    spans = _spans(face)
    if box is None or spans is None:
        return None
    x0, x1, y0, y1, z0, z1, r = box
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = spans
    operation = str(args.get("operation") or "new")
    cutting = operation == "cut"
    kind = face.get("kind")
    if kind == "plane":
        normal = face.get("normal") or []
        if len(normal) != 3:
            return None
        sign = -1 if cutting else 1   # a cut's walls face INTO the block
        if not cutting and _along(normal, 2):
            top = normal[2] > 0
            plane = z1 if top else z0
            if (_near(fz0, plane) and _near(fz1, plane) and _near(fx0, x0)
                    and _near(fx1, x1) and _near(fy0, y0) and _near(fy1, y1)):
                return {"part": "the top of the block" if top else "the bottom of the block"}
            return None
        for axis, lo, hi, other in ((0, x0, x1, (y0 + r, y1 - r)),
                                    (1, y0, y1, (x0 + r, x1 - r))):
            if not _along(normal, axis):
                continue
            outward = sign * normal[axis] > 0
            plane = hi if outward else lo
            lo_f, hi_f = spans[axis]
            u0, u1 = spans[1 - axis]
            if not (_near(lo_f, plane) and _near(hi_f, plane)):
                continue
            if not (_near(u0, other[0]) and _near(u1, other[1])):
                continue
            z_ok = (_near(fz0, z0) and _near(fz1, z1)) if not cutting \
                else (fz0 >= z0 - TOL_MM and fz1 <= z1 + TOL_MM)
            if not z_ok:
                continue
            name = {(0, True): "+X", (0, False): "-X", (1, True): "+Y",
                    (1, False): "-Y"}[(axis, outward)]
            return {"part": (f"the {name} wall of the opening it cut" if cutting
                             else f"the {name} side of the block")}
        return None
    if kind == "cylinder" and r > 0 and _along(face.get("axis"), 2):
        if bool(face.get("concave")) != cutting:
            return None
        radius, point = face.get("radius_mm"), face.get("axis_point_mm")
        if radius is None or not point or not _near(radius, r):
            return None
        corner = [(cx, cy) for cx in (x0 + r, x1 - r) for cy in (y0 + r, y1 - r)]
        if not any(_near(point[0], cx) and _near(point[1], cy) for cx, cy in corner):
            return None
        z_ok = (_near(fz0, z0) and _near(fz1, z1)) if not cutting \
            else (fz0 >= z0 - TOL_MM and fz1 <= z1 + TOL_MM)
        if not z_ok:
            return None
        return {"part": f"a R{_g(r)} rounded corner of the block at {_at(point[0], point[1])}"
                if not cutting else f"a R{_g(r)} corner of the opening at "
                                    f"{_at(point[0], point[1])}"}
    return None


def _cut_pocket(args, face, params, top_z):
    n = {k: _num(args.get(k), params) for k in
         ("center_x_mm", "center_y_mm", "length_mm", "width_mm", "depth_mm")}
    spans = _spans(face)
    if any(v is None for v in n.values()) or spans is None or face.get("kind") != "plane":
        return None
    normal = face.get("normal") or []
    if len(normal) != 3:
        return None
    cx, cy, ln, wd, depth = (n["center_x_mm"], n["center_y_mm"], n["length_mm"],
                             n["width_mm"], n["depth_mm"])
    x0, x1, y0, y1 = cx - ln / 2, cx + ln / 2, cy - wd / 2, cy + wd / 2
    (fx0, fx1), (fy0, fy1), (fz0, fz1) = spans
    if _along(normal, 2) and normal[2] > 0:
        if not (_near(fx0, x0) and _near(fx1, x1) and _near(fy0, y0) and _near(fy1, y1)
                and _near(fz0, fz1)):
            return None
        if top_z is not None and not _near(fz0, top_z - depth):
            return None
        return {"part": f"the floor of the {_g(ln)} x {_g(wd)} pocket"}
    for axis, lo, hi, other in ((0, x0, x1, (y0, y1)), (1, y0, y1, (x0, x1))):
        if not _along(normal, axis):
            continue
        plane = lo if normal[axis] > 0 else hi      # a wall faces INTO the pocket
        lo_f, hi_f = spans[axis]
        u0, u1 = spans[1 - axis]
        if (_near(lo_f, plane) and _near(hi_f, plane) and _near(u0, other[0])
                and _near(u1, other[1]) and _near(fz1 - fz0, depth)
                and (top_z is None or _near(fz1, top_z))):
            side = {(0, True): "-X", (0, False): "+X", (1, True): "-Y",
                    (1, False): "+Y"}[(axis, normal[axis] > 0)]
            return {"part": f"the {side} wall of the {_g(ln)} x {_g(wd)} pocket"}
    return None


def _fillet(args, face, params):
    r = _num(args.get("radius_mm"), params)
    if r is None or face.get("kind") != "cylinder" or face.get("concave") is True:
        return None
    radius = face.get("radius_mm")
    if radius is None or not _near(radius, r):
        return None
    where = str(args.get("where") or "all")
    vertical = _along(face.get("axis"), 2)
    if where in ("vertical", "outer_vertical") and not vertical:
        return None
    if where in ("top", "bottom") and vertical:
        return None
    return {"part": f"an R{_g(r)} rounded edge"}


def _chamfer(args, face, params):
    d = _num(args.get("distance_mm"), params)
    spans = _spans(face)
    normal = face.get("normal") or []
    if d is None or face.get("kind") != "plane" or spans is None or len(normal) != 3:
        return None
    slanted = [i for i in range(3) if abs(normal[i]) >= _COS_45 - 0.02]
    flat = [i for i in range(3) if abs(normal[i]) <= 0.02]
    if len(slanted) != 2 or len(flat) != 1:
        return None
    if all(_near(spans[i][1] - spans[i][0], d, 0.1) for i in slanted):
        return {"part": f"a {_g(d)} mm chamfer"}
    return None


def _body_top(recipe: list[dict], before: int, body: str, params) -> float | None:
    """The top of *body* where entry *before* finds it, when the recipe says so.

    Only a body made, and so far added to, by `extrude_rectangle` is known; any
    other history leaves it unknown and the pocket matches on its footprint and
    depth alone.
    """
    top = None
    for entry in recipe[:before]:
        a = entry.get("args") or {}
        if str(a.get("body_name") or "") != body:
            continue
        if entry.get("action") != "extrude_rectangle":
            if entry.get("action") in ("cut_pocket", "hole", "user_parameters"):
                continue
            return None
        box = _rect(a, params)
        if box is None:
            return None
        if a.get("operation", "new") == "cut":
            continue
        top = box[5] if top is None or a.get("operation") == "new" else max(top, box[5])
    return top


# ── the public face of the module ───────────────────────────────────────────

def origins(recipe: list[dict] | None, face: dict,
            parameters: dict | None = None) -> list[Origin]:
    """Every action of *recipe* whose prediction matches *face*, in order.

    *face* is a descriptor in the kernel's field names (`faces.normalize`'s
    output). *parameters* is `parameter_table(plan)`, so a slot given as
    "plate_t + 1" is read. An empty list means no action claims the face.
    """
    found: list[Origin] = []
    if not isinstance(face, dict) or not recipe:
        return found
    body = str(face.get("body") or "")
    for index, entry in enumerate(recipe):
        action = str(entry.get("action") or "")
        args = entry.get("args") or {}
        made = str(args.get("body_name") or "")
        if action not in _PREDICTORS or not made:
            continue
        if _final_name(made, index, recipe) != body:
            continue
        if action == "cut_pocket":
            top = _body_top(recipe, index, made, parameters)
            hit = _cut_pocket(args, face, parameters, top)
        else:
            hit = _PREDICTORS[action](args, face, parameters)
        if hit:
            found.append(Origin(entry=index + 1, action=action, body=made, **hit))
    return found


_PREDICTORS = {"hole": _hole, "extrude_rectangle": _extrude_rectangle,
               "cut_pocket": _cut_pocket, "fillet_edges": _fillet,
               "chamfer_edges": _chamfer}


def made_by(recipe: list[dict] | None, face: dict,
            parameters: dict | None = None) -> Origin | None:
    """The one action that made *face*, or None when none does or several could.

    Several is a real answer (two blocks on one plane), but not one to act on, so
    it is None here and the caller can ask `origins` for the candidates.
    """
    found = origins(recipe, face, parameters)
    return found[0] if len(found) == 1 else None


def lines(recipe: list[dict] | None, faces: list[dict],
          parameters: dict | None = None) -> list[str]:
    """One line per face of *faces*, parallel to it, saying which action made it.

    "" for a face no action claims (it gets no line rather than a doubtful one).
    Two faces made by the same action are told so, since a change to an action
    changes every face it made.
    """
    found = [origins(recipe, f, parameters) for f in faces]
    out: list[str] = []
    for i, cands in enumerate(found):
        if len(cands) == 1:
            o = cands[0]
            text = o.line()
            twins = [j + 1 for j, other in enumerate(found)
                     if j != i and len(other) == 1 and other[0].entry == o.entry]
            if twins:
                text += (f"; so are picked face{'s' if len(twins) > 1 else ''} "
                         + ", ".join(str(t) for t in twins))
            out.append(text)
        elif cands:
            out.append("could be made by action "
                       + " or ".join(str(o.entry) for o in cands)
                       + " (more than one action fits it): do not assume which")
        else:
            out.append("")
    return out
