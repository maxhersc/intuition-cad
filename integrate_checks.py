"""`integrate`: whether the parts of an assembly meet (ENGINEERING_MCP.md sections 4, 5).

The harness side of the question, with no kernel in it: each declared
INTERFACE (`contract.py`: an id, one owner, its users, a `kind` and a `spec` of
numbers) is read against the numbers the kernel measured, through a `measure`
function the caller passes (`llm.measure`; the tests pass a scripted one). The
kernel's own questions are `measure.py`'s `distance` and `integrate.py`'s
`cylinders` and `contact_area`.

FOUR KINDS are measured, and each says which numbers it needs. A spec NAMES BODIES
(or a part, for every body of it), in the assembly's own names (`Shoulder.horn`);
there is no language for marking faces.

    gap       {a, b, min_mm?, max_mm?}   the least distance between the two
    contact   {a, b, tol_mm?, min_area_mm2?}   they touch, and do not overlap; with
              `min_area_mm2` the flat area they share must reach it
    fit       {shaft, bore, shaft_dia_mm?, bore_dia_mm?, min_clearance_mm?,
              max_clearance_mm?, fit_class?}   the DIAMETRAL clearance between a
              shaft cylinder and the bore coaxial with it (negative: an
              interference fit)
    coaxial   {a, b, tol_mm?, tol_deg?, a_dia_mm?, b_dia_mm?, a_near?, b_near?}
              the axes of one cylindrical face of each lie on one line

INSTRUMENT HONESTY (CLAUDE.md, D0): an interface is NOT MEASURED, never passed,
when its kind is none of these, its spec names no body the assembly has, the
numbers it would be compared with are not stated, or the bodies hold more than one
candidate and the spec does not say which. The reason names what to add. A
`fit_class` ("H7/g6") is echoed, never computed: no tolerance table is stored in
this repository, so the limits are the numbers the caller states.

Nothing here refuses and nothing writes a file but `report`'s caller.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import contract as contract_mod

PASS, FAIL, NOT_MEASURED = "PASS", "FAIL", "NOT MEASURED"
KINDS = ("gap", "contact", "fit", "coaxial")

#: Most body pairs one interface will measure before it asks to be told which.
MAX_PAIRS = 120
#: Two cylinder axes count as one line within these (the defaults of `coaxial`).
COAXIAL_MM, COAXIAL_DEG = 0.05, 0.5
#: Two diameters are the same cylinder when they differ by less than this (mm).
DIA_MATCH_MM = 0.05


@dataclass
class Result:
    id: str
    kind: str
    status: str
    says: str = ""
    measured: str = ""
    reason: str = ""
    numbers: dict = field(default_factory=dict)

    def line(self) -> str:
        head = f"{self.status:<12} {self.id} ({self.kind or 'no kind'})"
        body = self.measured if self.status != NOT_MEASURED else self.reason
        if self.status == NOT_MEASURED and self.measured:
            body = f"{self.reason} [{self.measured}]"
        return f"{head}: {body}" if body else head

    def as_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "status": self.status,
                "says": self.says, "measured": self.measured, "reason": self.reason,
                "numbers": self.numbers}


class MeasureError(Exception):
    """The kernel could not answer: its sentence."""


@dataclass
class Scene:
    """What the assembly holds, and how to ask the kernel about it."""
    bodies: list[str]
    parts: dict[str, list[str]]                 # part name -> its body names
    measure: object                              # (query, **args) -> dict

    def resolve(self, name) -> list[str] | None:
        """The bodies a spec's name stands for: a body, or every body of a part."""
        name = str(name or "").strip()
        if name in self.bodies:
            return [name]
        if name in self.parts:
            return list(self.parts[name])
        return None

    def ask(self, query, **args) -> dict:
        try:
            return self.measure(query, **args)
        except MeasureError:
            raise
        except Exception as exc:    # noqa: BLE001 — the kernel's sentence is the answer
            raise MeasureError(str(exc).strip().splitlines()[-1] if str(exc).strip() else repr(exc)) from None

    def have(self) -> str:
        return (f"the assembly has parts {', '.join(self.parts) or 'none'} and bodies "
                f"{', '.join(self.bodies[:12])}{' ...' if len(self.bodies) > 12 else ''}")


def _num(spec: dict, *names):
    """The first of *names* the spec states as a number, else None."""
    for name in names:
        value = spec.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
    return None


def _nm(reason: str, interface_id: str, kind: str, says: str = "", measured: str = "",
        numbers: dict | None = None) -> Result:
    return Result(interface_id, kind, NOT_MEASURED, says, measured, reason, numbers or {})


def _bodies(scene: Scene, spec: dict, key: str):
    """(bodies, reason): the bodies spec[key] names, else why not."""
    if key not in spec:
        return None, f"the spec has no `{key}`: name the body (or part) it is about"
    found = scene.resolve(spec[key])
    if found is None:
        return None, f"`{key}` is {spec[key]!r}, which is no body or part here ({scene.have()})"
    return found, ""


# ── one interface ───────────────────────────────────────────────────────────

def check_interface(iid: str, interface: dict, scene: Scene) -> Result:
    """Measure one declared interface. Never raises."""
    kind = str(interface.get("kind") or "").strip().lower()
    says = interface.get("says") or ""
    spec = interface.get("spec") if isinstance(interface.get("spec"), dict) else {}
    if not kind:
        return _nm("it has no `kind`: say `gap`, `contact`, `fit` or `coaxial` so integrate "
                   "knows what to measure (its spec numbers alone say nothing about the "
                   "bodies)", iid, kind, says)
    if kind not in KINDS:
        return _nm(f"`{kind}` is not a kind integrate measures (it measures {', '.join(KINDS)}); "
                   f"the spec is numbers for the people who build to it", iid, kind, says)
    try:
        return {"gap": _gap, "contact": _contact, "fit": _fit, "coaxial": _coaxial}[kind](
            iid, kind, says, spec, scene)
    except MeasureError as exc:
        return _nm(f"the kernel could not measure it: {exc}", iid, kind, says)


def _pairs(iid, kind, says, spec, scene, ka="a", kb="b"):
    a, why = _bodies(scene, spec, ka)
    if a is None:
        return None, None, _nm(why, iid, kind, says)
    b, why = _bodies(scene, spec, kb)
    if b is None:
        return None, None, _nm(why, iid, kind, says)
    if len(a) * len(b) > MAX_PAIRS:
        return None, None, _nm(f"{len(a)} x {len(b)} body pairs is more than {MAX_PAIRS}: name "
                               f"the bodies that meet, not whole parts", iid, kind, says)
    return a, b, None


def _gap(iid, kind, says, spec, scene):
    a, b, problem = _pairs(iid, kind, says, spec, scene)
    if problem:
        return problem
    least, overlap, where = None, 0.0, ""
    for x in a:
        for y in b:
            if x == y:
                continue
            answer = scene.ask("distance", a=x, b=y)
            d = float(answer.get("distance_mm", 0.0))
            if answer.get("relation") == "overlapping":
                overlap += float(answer.get("overlap_mm3", 0.0))
            if least is None or d < least:
                least, where = d, f"{x} to {y}"
    if least is None:
        return _nm("`a` and `b` name the same body, so there is no gap", iid, kind, says)
    lo, hi = _num(spec, "min_mm", "min"), _num(spec, "max_mm", "max")
    numbers = {"gap_mm": least, "overlap_mm3": overlap, "min_mm": lo, "max_mm": hi}
    measured = f"gap {least:.3f} mm ({where})"
    if overlap > 0:
        return Result(iid, kind, FAIL, says, f"the bodies OVERLAP by {overlap:.3f} mm3, so "
                      f"there is no gap ({where})", numbers=numbers)
    if lo is None and hi is None:
        return _nm("the spec states no `min_mm` or `max_mm`, so there is nothing to hold the gap "
                   "to", iid, kind, says, measured, numbers)
    bad = []
    if lo is not None and least < lo - 1e-9:
        bad.append(f"{lo - least:.3f} mm short of the minimum {lo:g}")
    if hi is not None and least > hi + 1e-9:
        bad.append(f"{least - hi:.3f} mm over the maximum {hi:g}")
    limits = " to ".join(f"{v:g}" for v in (lo, hi) if v is not None)
    return Result(iid, kind, FAIL if bad else PASS, says,
                  f"{measured}; " + ("; ".join(bad) if bad else f"within {limits} mm"),
                  numbers=numbers)


def _contact(iid, kind, says, spec, scene):
    a, b, problem = _pairs(iid, kind, says, spec, scene)
    if problem:
        return problem
    tol = _num(spec, "tol_mm") or 0.01
    least, overlap, where = None, 0.0, ""
    for x in a:
        for y in b:
            if x == y:
                continue
            answer = scene.ask("distance", a=x, b=y)
            d = float(answer.get("distance_mm", 0.0))
            if answer.get("relation") == "overlapping":
                overlap += float(answer.get("overlap_mm3", 0.0))
            if least is None or d < least:
                least, where = d, f"{x} to {y}"
    if least is None:
        return _nm("`a` and `b` name the same body", iid, kind, says)
    numbers = {"gap_mm": least, "overlap_mm3": overlap, "tol_mm": tol}
    if overlap > 0:
        return Result(iid, kind, FAIL, says, f"the bodies OVERLAP by {overlap:.3f} mm3: they "
                      f"interpenetrate instead of touching ({where})", numbers=numbers)
    if least > tol:
        return Result(iid, kind, FAIL, says, f"{least:.3f} mm apart ({where}); they should "
                      f"touch within {tol:g} mm", numbers=numbers)
    area, curved = 0.0, False
    need = _num(spec, "min_area_mm2")
    for x in a:
        for y in b:
            if x != y:
                shared = scene.ask("contact_area", a=x, b=y, tol_mm=max(tol, 0.01))
                area += float(shared.get("area_mm2", 0.0))
                curved = curved or bool(shared.get("curved_contact"))
    numbers.update({"area_mm2": area, "curved_contact": curved, "min_area_mm2": need})
    measured = (f"touching within {tol:g} mm ({where}); flat contact {area:.2f} mm2"
                + (" (a curved face also touches: its area is not counted)" if curved else ""))
    if need is None:
        return Result(iid, kind, PASS, says, measured, numbers=numbers)
    if area >= need - 1e-9:
        return Result(iid, kind, PASS, says, f"{measured}; at least {need:g} mm2", numbers=numbers)
    if curved:
        return _nm(f"a curved face touches too and its area is not measured, so {need:g} mm2 "
                   f"cannot be confirmed", iid, kind, says, measured, numbers)
    return Result(iid, kind, FAIL, says, f"{measured}; short of the {need:g} mm2 stated",
                  numbers=numbers)


# ── cylinders ───────────────────────────────────────────────────────────────

def _unit3(v) -> list[float]:
    v = [float(x) for x in v]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _line_offset(c1: dict, c2: dict) -> tuple[float, float]:
    """(angle in degrees between the two axes, mm the second axis is off the
    first line at the second's own point)."""
    u = _unit3(c1["axis"])
    w = _unit3(c2["axis"])
    dot = max(-1.0, min(1.0, abs(sum(p * q for p, q in zip(u, w)))))
    angle = math.degrees(math.acos(dot))
    d = [q - p for p, q in zip(c1["point_mm"], c2["point_mm"])]
    along = sum(p * q for p, q in zip(d, u))
    perp = [x - along * y for x, y in zip(d, u)]
    return angle, math.sqrt(sum(v * v for v in perp))


def _axes(cylinders: list[dict]) -> list[list[dict]]:
    """The cylinders grouped by the line their axis lies on."""
    groups: list[list[dict]] = []
    for cyl in cylinders:
        for group in groups:
            angle, off = _line_offset(group[0], cyl)
            if angle < 0.1 and off < 1e-3:
                group.append(cyl)
                break
        else:
            groups.append([cyl])
    return groups


def _pick(cands: list[dict], dia, near, label: str, dia_key: str = "a diameter",
          need_dia: bool = True):
    """(cylinder, reason). *dia*: a stated diameter, *near*: a stated point;
    with neither, the cylinders must all lie on one axis and a stated diameter
    is then needed if they differ."""
    if dia is not None:
        cands = [c for c in cands if abs(c["diameter_mm"] - dia) <= DIA_MATCH_MM]
        if not cands:
            return None, f"{label} has no cylinder of diameter {dia:g} mm"
    if near is not None:
        def dist(c):
            u = _unit3(c["axis"])
            d = [p - q for p, q in zip(near, c["point_mm"])]
            along = sum(p * q for p, q in zip(d, u))
            return math.sqrt(sum((x - along * y) ** 2 for x, y in zip(d, u)))
        best = min(cands, key=dist)
        cands = [c for c in cands if _line_offset(best, c)[1] < 1e-3 and _line_offset(best, c)[0] < 0.1]
    groups = _axes(cands)
    if len(groups) > 1:
        return None, (f"{label} has {len(groups)} cylinders on different axes (diameters "
                      f"{', '.join(sorted({f'{c['diameter_mm']:g}' for c in cands}))} mm): say which "
                      f"with {dia_key}")
    sizes = sorted({round(c["diameter_mm"], 3) for c in groups[0]})
    if need_dia and len(sizes) > 1 and dia is None:
        return None, (f"{label} has stepped cylinders on one axis (diameters "
                      f"{', '.join(f'{s:g}' for s in sizes)} mm): say which with {dia_key}")
    return max(groups[0], key=lambda c: c["area_mm2"]), ""


def _cylinders(scene: Scene, body: str, kind: str | None):
    answer = scene.ask("cylinders", body=body)
    rows = [c for c in answer.get("cylinders") or [] if kind in (None, c.get("kind"))]
    return rows


def _fit(iid, kind, says, spec, scene):
    shaft_b, why = _bodies(scene, spec, "shaft")
    if shaft_b is None:
        return _nm(why, iid, kind, says)
    bore_b, why = _bodies(scene, spec, "bore")
    if bore_b is None:
        return _nm(why, iid, kind, says)
    if len(shaft_b) != 1 or len(bore_b) != 1:
        return _nm("`shaft` and `bore` each name ONE body; a part with several bodies is ambiguous, "
                   "name the body", iid, kind, says)
    shaft_cands = _cylinders(scene, shaft_b[0], "shaft")
    if not shaft_cands:
        return _nm(f"{shaft_b[0]} has no cylindrical shaft face (a convex cylinder)", iid, kind, says)
    shaft, why = _pick(shaft_cands, _num(spec, "shaft_dia_mm"), None, shaft_b[0], "`shaft_dia_mm`")
    if shaft is None:
        return _nm(why, iid, kind, says)
    bore_cands = _cylinders(scene, bore_b[0], "bore")
    if not bore_cands:
        return _nm(f"{bore_b[0]} has no cylindrical bore face (a concave cylinder)", iid, kind, says)
    dia = _num(spec, "bore_dia_mm")
    coaxial = [c for c in bore_cands if (lambda ao: ao[0] <= COAXIAL_DEG and ao[1] <= 0.5)(
        _line_offset(shaft, c))]
    if dia is not None:
        coaxial = [c for c in coaxial if abs(c["diameter_mm"] - dia) <= DIA_MATCH_MM]
    note = f" ({spec['fit_class']} is the person's label: the limits are the numbers stated)" \
        if spec.get("fit_class") else ""
    if not coaxial:
        near = min(bore_cands, key=lambda c: _line_offset(shaft, c)[1])
        angle, off = _line_offset(shaft, near)
        return Result(iid, kind, FAIL, says,
                      f"no bore in {bore_b[0]} lies on the axis of the {shaft['diameter_mm']:g} mm "
                      f"shaft of {shaft_b[0]}: the nearest ({near['diameter_mm']:g} mm) is "
                      f"{off:.3f} mm off its axis and {angle:.2f} degrees from parallel",
                      numbers={"shaft_dia_mm": shaft["diameter_mm"], "offset_mm": off,
                               "angle_deg": angle})
    sizes = sorted({round(c["diameter_mm"], 3) for c in coaxial})
    if len(sizes) > 1:
        return _nm(f"{bore_b[0]} has {len(sizes)} coaxial bores of diameters "
                   f"{', '.join(f'{s:g}' for s in sizes)} mm: say which with `bore_dia_mm`",
                   iid, kind, says)
    bore = max(coaxial, key=lambda c: c["area_mm2"])
    angle, off = _line_offset(shaft, bore)
    clearance = bore["diameter_mm"] - shaft["diameter_mm"]
    lo, hi = _num(spec, "min_clearance_mm"), _num(spec, "max_clearance_mm")
    numbers = {"shaft_dia_mm": shaft["diameter_mm"], "bore_dia_mm": bore["diameter_mm"],
               "clearance_mm": round(clearance, 4), "offset_mm": off, "angle_deg": angle,
               "min_clearance_mm": lo, "max_clearance_mm": hi}
    measured = (f"shaft {shaft['diameter_mm']:g} mm in bore {bore['diameter_mm']:g} mm: diametral "
                f"clearance {clearance:.4f} mm" + (" (an interference)" if clearance < 0 else "")
                + f", axes {off:.3f} mm apart" + note)
    if lo is None and hi is None:
        return _nm("the spec states no `min_clearance_mm` or `max_clearance_mm` (and none is computed "
                   "from a fit class: no tolerance table is stored), so the clearance cannot be "
                   "held to anything", iid, kind, says, measured, numbers)
    bad = []
    if lo is not None and clearance < lo - 1e-9:
        bad.append(f"{lo - clearance:.4f} mm tighter than the minimum {lo:g}")
    if hi is not None and clearance > hi + 1e-9:
        bad.append(f"{clearance - hi:.4f} mm looser than the maximum {hi:g}")
    return Result(iid, kind, FAIL if bad else PASS, says,
                  measured + "; " + ("; ".join(bad) if bad else "within the stated limits"),
                  numbers=numbers)


def _point(value):
    if (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
        return [float(v) for v in value]
    return None


def _coaxial(iid, kind, says, spec, scene):
    chosen = []
    for key in ("a", "b"):
        bodies, why = _bodies(scene, spec, key)
        if bodies is None:
            return _nm(why, iid, kind, says)
        if len(bodies) != 1:
            return _nm(f"`{key}` names a part with {len(bodies)} bodies: name the body", iid, kind, says)
        cands = _cylinders(scene, bodies[0], None)
        if not cands:
            return _nm(f"{bodies[0]} has no cylindrical face", iid, kind, says)
        near = _point(spec.get(f"{key}_near"))
        cyl, why = _pick(cands, _num(spec, f"{key}_dia_mm"), near, bodies[0],
                         f"`{key}_dia_mm` or `{key}_near` (a point)", need_dia=False)
        if cyl is None:
            return _nm(why, iid, kind, says)
        chosen.append((bodies[0], cyl))
    (an, ac), (bn, bc) = chosen
    tol = _num(spec, "tol_mm") or COAXIAL_MM
    tol_deg = _num(spec, "tol_deg") or COAXIAL_DEG
    angle, off = _line_offset(ac, bc)
    numbers = {"offset_mm": off, "angle_deg": angle, "tol_mm": tol, "tol_deg": tol_deg}
    measured = (f"axes of {an} (dia {ac['diameter_mm']:g}) and {bn} (dia {bc['diameter_mm']:g}): "
                f"{off:.4f} mm apart, {angle:.3f} degrees from parallel")
    bad = []
    if off > tol:
        bad.append(f"{off - tol:.4f} mm over the {tol:g} mm tolerance")
    if angle > tol_deg:
        bad.append(f"{angle - tol_deg:.3f} degrees over the {tol_deg:g} degree tolerance")
    return Result(iid, kind, FAIL if bad else PASS, says,
                  measured + "; " + ("; ".join(bad) if bad else "coaxial"), numbers=numbers)


# ── envelopes ───────────────────────────────────────────────────────────────

def check_envelope(part: str, box: dict, actual: dict) -> Result:
    """A part's own box (`{min, max}` from the kernel, in the assembly's frame)
    inside the envelope the contract gives it."""
    over = contract_mod.box_overflow(actual, box)
    size = [round(actual["max"][i] - actual["min"][i], 3) for i in range(3)]
    measured = (f"{size[0]:g} x {size[1]:g} x {size[2]:g} mm at "
                f"[{actual['min'][0]:g}, {actual['min'][1]:g}, {actual['min'][2]:g}]")
    return Result(f"envelope:{part}", "envelope", FAIL if over else PASS,
                  f"{part} stays inside its envelope",
                  measured + ("; leaves its envelope: " + "; ".join(over) if over
                              else "; inside its envelope"),
                  numbers={"overflow": over})


def envelope_owner(name: str, parts: dict, designs: dict) -> str | None:
    """The assembly part an envelope key stands for: a part of that name (any
    case), or the part that placed the design of that name (`stem` or path)."""
    key = name.strip().lower()
    for part in parts:
        if part.lower() == key:
            return part
    for part, design in designs.items():
        rel = str(design).lower()
        stem = rel.rsplit("/", 1)[-1].removesuffix(".py")
        if key in (rel, stem):
            return part
    return None


# ── the report ──────────────────────────────────────────────────────────────

def summary_line(results: list[Result], pairs: list[dict]) -> str:
    n = {PASS: 0, FAIL: 0, NOT_MEASURED: 0}
    for r in results:
        n[r.status] += 1
    interfering = sum(1 for p in pairs if p.get("verdict") == "interfering")
    return (f"{len(pairs)} part pairs ({interfering} interfering); {len(results)} checks: "
            f"{n[PASS]} pass, {n[FAIL]} FAIL, {n[NOT_MEASURED]} NOT MEASURED")


def pair_lines(pairs: list[dict]) -> list[str]:
    out = []
    for p in pairs:
        joined = f" [joint {', '.join(p['joints'])}]" if p.get("joints") else ""
        if p["verdict"] == "far":
            what = f"far (at least {p['at_least_mm']:g} mm apart by their boxes)"
        elif p["verdict"] == "interfering":
            what = f"INTERFERING, {p['overlap_mm3']:g} mm3 shared"
        elif p["verdict"] == "touching":
            what = "touching, no gap"
        elif p.get("gap_mm") is None:
            what = "not measured"
        else:
            what = f"clear, gap {p['gap_mm']:g} mm"
        out.append(f"  {p['a']} / {p['b']}: {what}{joined}")
    return out
