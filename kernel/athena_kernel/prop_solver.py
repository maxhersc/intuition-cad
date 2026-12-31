"""What a rotor does in a stream: a propeller, a fan, a hovering rotor, a marine propeller, a wind or
a water turbine. Thrust, torque, power and efficiency, what each part of the blade sees and
carries, and the bending at its root.

    solve(blade, rpm, speed_m_s, ..., mode="propeller" | "turbine")     one running point
    sweep(blade, rpms, speeds, ...)                                     many
    match(blade, drive, speed_m_s, ...)     where a motor's (or a load's) torque meets the rotor's
    design(thrust_n= | power_w=, ...)       the chord and pitch of least induced loss

THE METHOD is blade element momentum theory: each ring of the disc gives the stream the push and
the swirl that its blade sections, read from their polars at their own angle, Reynolds and Mach
number, are given by it. Both are put in one equation in the inflow angle phi (Ning, "A simple
solution method for the blade element momentum equations with guaranteed convergence", Wind
Energy 17, 2014), multiplied through by sin phi so that it holds with no stream at all (hover):

    V (|sin| cos + kt) - W r (sin |sin| - kn) = 0        kn, kt = solidity (cn, ct) / (4 F)

It changes sign between 0 and 90 degrees for any rotor that pushes the stream the way it goes, or
is pushed by it, so a bracketed search cannot miss. F is Prandtl's loss at the tip and the hub.
Where a rotor holds back more than 0.4 of the stream (a loaded turbine, a windmilling propeller)
momentum theory fails and Buhl's curve through the measurements replaces it (NREL/TP-500-36834).
`design` is Betz's condition as Adkins and Liebeck solve it (J. Propulsion and Power 10, 1994),
written with the wake's own speed so that it too holds in hover.

Each ring stands alone and the stream is even and along the shaft. A section turning past its
stall near the hub lifts more than its polar says, and nothing here adds that.

UNITS mm, deg, m/s, rpm, N, N m, W. A propeller's thrust pulls against the stream and its torque
and power are what it takes; a turbine's thrust pushes it downstream and its torque and power are
what it gives. No FreeCAD here (`tests/test_prop_solver.py`)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from . import motors
from .stress_inputs import NotMeasured
from .wing_solver import LeastPressure, SectionReader, _r

ASSUMPTIONS = (
    "each ring of the disc stands alone; the stream is steady, even and along the shaft",
    "sections are read from their two-dimensional polars: what turning adds to a stalled section "
    "near the hub is not in the figures",
    "no body, duct, ground or second rotor near it; the blade does not bend or twist",
)
MODES = ("propeller", "turbine")
#: The NREL Phase VI rotor (NREL/TP-500-29955), its torque read off a chart: with polars solved
#: here -0.2 % at 7 m/s, +25 % at 10, +75 % at 13 and +116 % at 15; with measured ones within 10 %
#: at 7 and 10, and 21 to 50 % LOW at 13 and 15 (docs/sim/aerodynamics.md).
STALLED_ROTOR = ("A stalled rotor is not predicted: against one measured turbine the torque was right within 1 % "
                 "before stall, 25 % high as it began and up to 116 % high deep in it (with measured section data, "
                 "up to 50 % low)")
HOLDS = 0.4                   # the share of the stream held back past which Buhl's curve is used
MACH_WARN, MACH_MOST = 0.7, 0.9
_PHI = np.concatenate([np.geomspace(1e-5, 0.02, 10), np.linspace(0.03, math.pi / 2, 44)])


@dataclass
class Blade:
    """One blade, hub to tip, and how many there are.

    stations  [{r_mm, chord_mm, pitch_deg, sweep_mm, coords}], two or more: pitch is the chord's
              angle to the plane it turns in, + leading edge into the stream for a propeller; sweep
              is how far the quarter chord lies back against the turning
    hub_mm, tip_mm  radii; None: the first and last station's"""
    stations: list
    hub_mm: float = None
    tip_mm: float = None
    count: int = 2


class _Elements:
    """The blade cut in rings, in metres and radians."""

    def __init__(self, blade, rings):
        try:
            rows = np.array([[float(s.get(k) or 0.0) for k in ("r_mm", "chord_mm", "pitch_deg", "sweep_mm")]
                             for s in blade.stations])
            if len(rows) < 2 or not np.isfinite(rows).all():
                raise ValueError
        except (TypeError, ValueError, AttributeError):
            raise NotMeasured("a blade is two stations or more of {r_mm, chord_mm, pitch_deg, "
                              "sweep_mm?, coords?}, numbers") from None
        r = rows[:, 0] * 1e-3
        if (np.diff(r) <= 0).any() or r[0] < 0 or (rows[:, 1] < 0).any() or rows[:, 1].max() <= 0:
            raise NotMeasured("a blade's stations go outward from the hub, with chords of 0 or more")
        if int(blade.count) != blade.count or blade.count < 1:
            raise NotMeasured("`count` is the number of blades, 1 or more")
        self.count = int(blade.count)
        self.hub = r[0] if blade.hub_mm is None else blade.hub_mm * 1e-3
        self.tip = r[-1] if blade.tip_mm is None else blade.tip_mm * 1e-3
        if not 0 <= self.hub < self.tip:
            raise NotMeasured("`hub_mm` and `tip_mm` are radii, the hub's the smaller")
        first, last = max(self.hub, r[0]), min(self.tip, r[-1])
        if last <= first:
            raise NotMeasured("no station lies between the hub and the tip")
        self.bare = ((first - self.hub) / self.tip, (self.tip - last) / self.tip)
        turn = np.linspace(0, math.pi, 2 * rings + 1)
        at = first + (last - first) * (1 - np.cos(turn)) / 2
        self.r, self.dr = at[1::2], np.diff(at[::2])
        self.chord = np.maximum(PchipInterpolator(r, rows[:, 1] * 1e-3)(self.r), 1e-9)
        self.pitch = np.radians(PchipInterpolator(r, rows[:, 2])(self.r))
        lean = PchipInterpolator(r, rows[:, 3] * 1e-3).derivative()(self.r)
        self.cos = 1 / np.sqrt(1 + lean ** 2)
        self.solidity = self.count * self.chord / (2 * math.pi * self.r)
        self.root = first
        self.shapes = [(ri, s["coords"]) for ri, s in zip(r, blade.stations) if s.get("coords") is not None]


def _loss(elements, sine, hub_loss):
    """Prandtl's factor for the blades being few, at the tip and (where there is one) the hub."""
    r, half = elements.r, elements.count / 2
    sine = np.maximum(sine, 1e-9)
    f = 2 / math.pi * np.arccos(np.exp(-np.minimum(half * (elements.tip - r) / (r * sine), 700)))
    if hub_loss and elements.hub > 0:
        f = f * 2 / math.pi * np.arccos(np.exp(-np.minimum(
            half * (r - elements.hub) / (elements.hub * sine), 700)))
    return np.maximum(f, 1e-6)


class _Ring:
    """The equation of every ring at one running point."""

    def __init__(self, elements, reader, side, speed, spin, nu, sound, hub_loss):
        self.e, self.reader, self.side, self.v, self.spin = elements, reader, side, speed, spin
        self.nu, self.sound, self.hub_loss = nu, sound, hub_loss
        self.round = spin * elements.r
        self.settle(np.hypot(speed, self.round))

    def settle(self, w):
        """Take the sections' polars and compressibility at the relative speeds *w*."""
        e = self.e
        self.w, normal = w, w * e.cos
        self.re = normal * e.chord * e.cos / self.nu
        self.mach = np.zeros(len(w)) if self.sound is None else normal / self.sound
        self.reader.prepare(e.r * 1e3, self.re)
        self.curves = np.array([self.reader.curve(r * 1e3, re) for r, re in zip(e.r, self.re)])
        # a polar made at rest is taken to Mach by Prandtl and Glauert's rule
        self.squeeze = (np.ones(len(w)) if self.reader.mach > 0 else
                        1 / np.sqrt(1 - np.minimum(self.mach, MACH_MOST) ** 2))
        drag = np.where(self.curves[:, 3] > 0.5, self.curves[:, 1], np.inf).min(1)
        self.least = np.where(np.isfinite(drag), drag, self.curves[:, 1].min(1))

    def sections(self, phi):
        alpha = np.degrees(self.side * (self.e.pitch - phi)) / self.e.cos
        cl, cd, cm, inside = self.reader.read(self.curves, alpha)
        cl = cl * self.squeeze * self.e.cos ** 2
        least = np.minimum(self.least, cd)
        return alpha, cl, least + (cd - least) * self.e.cos ** 3, cm, inside

    def terms(self, phi):
        """What the equation is made of at *phi*: (axial, around), each the stream's share of the
        relative speed times |sin phi|, and the coefficients."""
        s, c = np.sin(phi), np.cos(phi)
        alpha, cl, cd, cm, inside = self.sections(phi)
        cn, ct = self.side * cl * c - cd * s, self.side * cl * s + cd * c
        f = _loss(self.e, np.abs(s), self.hub_loss)
        kn, kt = self.e.solidity * cn / (4 * f), self.e.solidity * ct / (4 * f)
        square = s * np.abs(s)
        axial = square - kn
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            k = np.where(s > 0, -kn / np.maximum(s * s, 1e-300), 0.0)
        held = (k > HOLDS / (1 - HOLDS)) & (self.v > 0)
        if held.any():
            # Buhl's CT = 8/9 + (4 F - 40/9) a + (50/9 - 4 F) a^2 met by the blades' 4 F k (1 - a)^2
            fh, kh = f[held], np.minimum(k[held], 1e12)
            b = 60 / 9 - 4 * fh
            rest = 4 / (b + np.sqrt(np.maximum(b * b + 8 * (4 * fh * (kh + 1) - 50 / 9), 0)))
            axial = axial.copy()
            axial[held] = square[held] / rest
        around = np.abs(s) * c + kt
        return axial, around, {"alpha": alpha, "cl": cl, "cd": cd, "cm": cm, "inside": inside,
                               "cn": cn, "ct": ct, "loss": f, "held": held}

    def miss(self, phi):
        axial, around, _ = self.terms(phi)
        return self.v * around - self.round * axial

    def root(self, start=None):
        """(phi, found, several): the inflow angle of each ring, on the side the stream goes
        first; the root nearest the angle with nothing induced where there is more than one.
        *start*: angles close to it already, tried before the whole range."""
        n = len(self.e.r)
        phi, found, several = np.arctan2(self.v, self.round), np.zeros(n, bool), np.zeros(n, bool)
        bare = phi.copy()
        if start is not None:
            a, b = start * 0.98, start * 1.02
            fa, fb = self.miss(a), self.miss(b)
            if (np.signbit(fa) != np.signbit(fb)).all():
                near = self._close(a, b, fa, fb, np.ones(n, bool))
                if not self.torn(near).any():
                    return near, np.ones(n, bool), several
        for grid in (_PHI, -_PHI[:-1]):
            left = np.where(~found)[0]
            if not len(left):
                break
            values = np.array([self.miss(np.full(n, g)) for g in grid])[:, left]
            change = np.signbit(values[1:]) != np.signbit(values[:-1])
            some = change.any(0)
            if not some.any():
                continue
            apart = np.where(change, np.abs((grid[1:, None] + grid[:-1, None]) / 2 - bare[left]), np.inf)
            pick, where = np.argmin(apart, 0)[some], np.zeros(n, bool)
            where[left[some]] = True
            a, b = phi.copy(), phi.copy()
            a[where], b[where] = grid[pick], grid[pick + 1]
            phi = np.where(where, self._close(a, b, self.miss(a), self.miss(b), where), phi)
            several[where] = change.sum(0)[some] > 1
            found |= where
        return phi, found, several

    def torn(self, phi):
        """Where the two sides of the equation do not meet at *phi*: a jump in a polar."""
        return np.abs(self.miss(phi)) > 1e-7 * np.hypot(self.v, self.round)

    def _close(self, a, b, fa, fb, where):
        """The root between a and b of the rings *where* it is bracketed: false position
        (Illinois), with a halving every third step to be sure."""
        for step in range(60):
            with np.errstate(divide="ignore", invalid="ignore"):
                x = np.where(step % 3 == 2, (a + b) / 2, b - fb * (b - a) / (fb - fa))
            x = np.where(np.isfinite(x), x, (a + b) / 2)
            fx = self.miss(x)
            same = np.signbit(fx) == np.signbit(fb)
            a, fa = np.where(same, a, b), np.where(same, fa / 2, fb)
            b, fb = x, fx
            if np.abs(b - a)[where].max() < 1e-11 or np.abs(fb)[where].max() < 1e-13 * self.round.max():
                break
        return b

    def run(self):
        phi = several = found = None
        for _ in range(12):
            before = several
            phi, found, several = self.root(None if phi is None or not found.all() else phi)
            several = several if before is None else several | before
            axial, around, got = self.terms(phi)
            sine = np.maximum(np.abs(np.sin(phi)), 1e-12)
            a, b = axial / sine, around / sine
            w = np.where(found, (self.v * a + self.round * b) / (a * a + b * b), np.hypot(self.v, self.round))
            moved = np.abs(w / self.w - 1).max()
            if moved < 1e-5:
                break
            self.settle(w)
        settled = moved < 1e-3
        return {**got, "phi": phi, "found": found, "several": several, "w": w, "torn": found & self.torn(phi), "settled": settled,
                "axial": w * np.sin(phi) - self.v, "swirl": self.round - w * np.cos(phi)}


def _positive(**values):
    for name, value in values.items():
        if not (isinstance(value, (int, float)) and math.isfinite(value) and value > 0):
            raise NotMeasured(f"`{name}` must be a number above 0")


def _reader(table):
    if table is None:
        raise NotMeasured("a rotor is worked out from its sections' polars: give `polar_table`")
    return table if isinstance(table, SectionReader) else SectionReader(table, -180.0, 180.0)


def solve(blade, rpm, speed_m_s, density, viscosity, sound, polar_table, mode="propeller", *,
          hub_loss=True, pressure_pa=None, vapour_pa=None, rings=40):
    """One running point of *blade* (`Blade`): see the module.

    sound        the fluid's speed of sound, m/s; None: compressibility is left out, and told
    polar_table  a `PolarTable` (its `station` is asked for as r_mm), or a `SectionReader` of one
    pressure_pa  the still fluid's absolute pressure at the shaft and `vapour_pa` its vapour
                 pressure: with both, a liquid is checked for cavitation, blade upward"""
    _positive(rpm=rpm, density=density, viscosity=viscosity)
    if sound is not None:
        _positive(sound=sound)
    if mode not in MODES:
        raise NotMeasured(f"`mode` is one of {', '.join(MODES)}")
    if not (isinstance(speed_m_s, (int, float)) and math.isfinite(speed_m_s)) or speed_m_s < 0:
        raise NotMeasured("`speed_m_s` is the stream along the shaft, 0 or more: a rotor sinking into its own "
                          "wake is outside momentum theory")
    if mode == "turbine" and speed_m_s == 0:
        raise NotMeasured("a turbine needs a stream: `speed_m_s` above 0")
    e = _Elements(blade, rings)
    spin, side = rpm * math.pi / 30, 1.0 if mode == "propeller" else -1.0
    ring = _Ring(e, _reader(polar_table), side, float(speed_m_s), spin, viscosity / density, sound, hub_loss)
    got = ring.run()
    push = 0.5 * density * got["w"] ** 2 * e.chord                   # N/m of one blade, per coefficient
    pull, drag = side * push * got["cn"] * e.dr, side * push * got["ct"] * e.dr
    thrust, torque = e.count * pull.sum(), e.count * (drag * e.r).sum()
    power, disc, turns = torque * spin, math.pi * e.tip ** 2, rpm / 60
    size, v, warnings = 2 * e.tip, float(speed_m_s), []
    out = {"mode": mode, "rpm": _r(rpm, 6), "speed_m_s": v, "thrust_n": _r(thrust), "torque_nm": _r(torque),
           "power_w": _r(power), "tip_speed_m_s": _r(spin * e.tip),
           "tip_mach": None if sound is None else _r(math.hypot(spin * e.tip, v) / sound)}
    if mode == "propeller":
        out.update(ct=_r(thrust / (density * turns ** 2 * size ** 4)),
                   cp=_r(power / (density * turns ** 3 * size ** 5)), advance_ratio=_r(v / (turns * size)),
                   efficiency=_r(thrust * v / power) if v > 0 and thrust > 0 and power > 0 else None,
                   figure_of_merit=(_r(thrust ** 1.5 / (math.sqrt(2 * density * disc) * power))
                                    if v == 0 and thrust > 0 and power > 0 else None))
        if power < 0:
            warnings.append("the stream turns it: it is windmilling, and `power_w` is below 0")
        elif thrust < 0 < v:
            warnings.append("it holds the stream back and still takes power to turn")
    else:
        stream = 0.5 * density * disc * v ** 2
        out.update(ct=_r(thrust / stream), cp=_r(power / (stream * v)), tip_speed_ratio=_r(spin * e.tip / v))
        if power < 0:
            warnings.append("it takes power to turn it at this speed: it does not run as a turbine")
    arm = e.r - e.root
    out["root_bending_nm"] = {"out_of_plane": _r((pull * arm).sum()), "in_plane": _r((drag * arm).sum()),
                              "at_r_mm": _r(e.root * 1e3)}
    out["stations"] = [{
        "r_mm": _r(e.r[i] * 1e3), "chord_mm": _r(e.chord[i] * 1e3), "pitch_deg": _r(math.degrees(e.pitch[i])),
        "inflow_deg": _r(math.degrees(got["phi"][i])), "alpha_deg": _r(got["alpha"][i]), "re": _r(ring.re[i], 4),
        "mach": None if sound is None else _r(ring.mach[i], 4), "cl": _r(got["cl"][i]), "cd": _r(got["cd"][i]),
        "inside": bool(got["inside"][i]), "found": bool(got["found"][i]), "loss": _r(got["loss"][i], 4),
        "speed_m_s": _r(got["w"][i]), "induced_axial_m_s": _r(got["axial"][i]),
        "induced_swirl_m_s": _r(got["swirl"][i])} for i in range(len(e.r))]
    # one blade's: along the shaft (the way `thrust_n` goes), and in the plane it turns in
    out["loads"] = [{"r_mm": _r(e.r[i] * 1e3), "width_mm": _r(e.dr[i] * 1e3), "axial_n": _r(pull[i]),
                     "in_plane_n": _r(drag[i]),
                     "twist_nmm": _r(push[i] * e.chord[i] * got["cm"][i] * e.dr[i] * 1e3)}
                    for i in range(len(e.r))]
    out["assumptions"] = [*ASSUMPTIONS, "`loads` are the fluid's on one blade: the blade's own mass pulling "
                          "outward as it turns is not among them"]
    out["warnings"] = warnings
    if pressure_pa is not None or vapour_pa is not None:
        out["cavitation"] = _cavitation(e, got, density, pressure_pa, vapour_pa, warnings)
    _validity(e, ring, got, mode, v, thrust, disc, density, out, warnings)
    return out


def _cavitation(e, got, density, pressure, vapour, warnings):
    if pressure is None or vapour is None:
        warnings.append("cavitation NOT MEASURED: state both `pressure_pa` (absolute, at the shaft) and "
                        "`vapour_pa`")
        return None
    if not e.shapes:
        warnings.append("cavitation NOT MEASURED: no station has the `coords` of its section")
        return None
    at = [r for r, _ in e.shapes]
    shapes = [LeastPressure(c) for _, c in e.shapes]
    cl = got["cl"] / e.cos ** 2
    least = np.array([np.interp(r, at, [s.at(c) for s in shapes]) if len(at) > 1 else shapes[0].at(c)
                      for r, c in zip(e.r, cl)])
    q = 0.5 * density * (got["w"] * e.cos) ** 2
    still = pressure - density * 9.80665 * e.r
    margin = (still - vapour) / q + least
    i = int(np.argmin(margin))
    if margin[i] < 0:
        warnings.append(f"CAVITATION: the pressure on the blade at {e.r[i] * 1e3:.4g} mm falls "
                        f"{-margin[i] * q[i]:.4g} Pa below the fluid's vapour pressure ({(margin < 0).sum()} of "
                        f"{len(cl)} rings): the flow would boil there and the thrust and torque do not hold")
    return {"least_pressure_pa": _r(still[i] + least[i] * q[i]), "vapour_pa": _r(vapour), "margin": _r(margin[i]),
            "cavitation_number": _r((still[i] - vapour) / q[i]), "pressure_coefficient": _r(least[i]),
            "r_mm": _r(e.r[i] * 1e3)}


def _where(e, mask):
    r = e.r[mask] * 1e3
    return f"{int(mask.sum())} of {len(e.r)} rings, between {r.min():.4g} and {r.max():.4g} mm"


def _validity(e, ring, got, mode, v, thrust, disc, density, out, warnings):
    """Everything that puts the point outside the method, in words."""
    outside = ~got["inside"]
    out["rings_outside_polar"] = int(outside.sum())
    carried = np.abs(got["w"] ** 2 * e.chord * got["cn"] * e.dr)
    if outside.any():
        share = carried[outside].sum() / max(carried.sum(), 1e-30)
        out["thrust_share_outside_polar"] = _r(share, 3)
        warnings.append(f"{_where(e, outside)}, read outside their polar's measured range ({100 * share:.3g} % of "
                        f"the thrust): the figures there are an extension, not a measurement")
    past = np.zeros(len(e.r), bool)
    for i in range(len(e.r)):
        side = 1 if got["alpha"][i] >= 0 else -1
        top = ring.reader.peak_at(float(e.r[i] * 1e3), float(ring.re[i]),
                                  ring.reader.curve(float(e.r[i] * 1e3), float(ring.re[i])), side)[1]
        past[i] = top is not None and side * got["alpha"][i] >= side * top
    out["rings_stalled"] = int(past.sum())
    if past.any():
        share = (carried[past].sum() / max(carried.sum(), 1e-30))
        out["thrust_share_stalled"] = _r(share, 3)
        warnings.append(f"STALLED: {_where(e, past)}, turn past their section's highest lift ({100 * share:.3g} % of "
                        f"the thrust), and that angle is itself an upper bound. " + STALLED_ROTOR)
    if not got["found"].all():
        warnings.append(f"NOT CONVERGED: no inflow angle was found for {_where(e, ~got['found'])}; they are taken "
                        f"with nothing induced")
    if not got["settled"]:
        warnings.append("NOT CONVERGED: the rings' Reynolds and Mach numbers were still changing")
    back = got["found"] & (got["phi"] < 0)
    if back.any():
        warnings.append(f"{_where(e, back)}, push the stream back the way it came"
                        + (": that is outside momentum theory" if v > 0 else ""))
    if got["several"].any():
        warnings.append(f"{_where(e, got['several'])}, have more than one flow that balances, as stalled sections "
                        f"do: the one nearest the undisturbed inflow is given")
    if got["torn"].any():
        warnings.append(f"{_where(e, got['torn'])}, sit where their polar jumps from one value to another: no "
                        f"steady flow balances there, and the angle of the jump is taken")
    if got["held"].any():
        out["rings_past_momentum_theory"] = int(got["held"].sum())
        warnings.append(f"{_where(e, got['held'])}, hold back more than {HOLDS:g} of the stream: Buhl's curve "
                        f"through measurements that scatter widely stands for momentum theory there")
    top = float(ring.mach.max())
    if top > MACH_WARN:
        warnings.append(f"sections reach Mach {top:.3g}: past about {MACH_WARN} shocks add drag that a polar "
                        f"made at rest does not have, so the torque is too low"
                        + ("" if top <= MACH_MOST else f"; past {MACH_MOST} the lift is not corrected further"))
    if ring.sound is None:
        warnings.append("no speed of sound was stated: compressibility is not in the figures")
    if e.bare[1] > 0.02 or e.bare[0] > 0.05:
        warnings.append(f"the stations leave {100 * e.bare[0]:.3g} % of the radius at the hub and "
                        f"{100 * e.bare[1]:.3g} % at the tip bare: nothing is counted there")


def sweep(blade, rpms, speeds, density, viscosity, sound, polar_table, mode="propeller", **more):
    """`solve`'s figures, without its stations, at every rpm of *rpms* with every speed of *speeds*."""
    reader = _reader(polar_table)
    keep = ("rpm", "speed_m_s", "thrust_n", "torque_nm", "power_w", "ct", "cp", "advance_ratio",
            "tip_speed_ratio", "efficiency", "figure_of_merit", "tip_mach", "rings_outside_polar",
            "thrust_share_outside_polar", "rings_stalled", "thrust_share_stalled", "cavitation", "warnings")
    return [{k: got[k] for k in keep if k in got} for rpm in rpms for v in speeds
            for got in [solve(blade, float(rpm), float(v), density, viscosity, sound, reader, mode, **more)]]


# ── what turns it, or what it turns ─────────────────────────────────────────

class _Drive:
    """The torque at the rotor's shaft against its speed: a motor's, or a stated curve."""

    def __init__(self, spec, ratio, mode):
        self.motor, self.notes, self.ratio, self.curve = None, [], ratio, None
        if isinstance(spec, motors.Motor):
            self.motor = spec
        elif isinstance(spec, dict) and spec.get("curve") is not None:
            try:
                points = np.array(sorted([float(a), float(b)] for a, b in spec["curve"]))
                if len(points) < 2 or not np.isfinite(points).all() or (np.diff(points[:, 0]) <= 0).any():
                    raise ValueError
            except (TypeError, ValueError):
                raise NotMeasured("`curve` is [[rpm, torque in N m], ...], two points or more") from None
            self.curve = points
        elif isinstance(spec, dict):
            self.motor = motors.motor(_from_kv(spec), "the drive")
            self.notes = list(self.motor.notes)
        else:
            raise NotMeasured("the drive is a motor's figures (as `motors` names them, or {kv_rpm_per_v, "
                              "resistance_ohm, no_load_current_a, voltage_v}) or {curve: [[rpm, N m], ...]}")
        if self.motor is not None and mode == "turbine":
            raise NotMeasured("a turbine is matched to its load: give {curve: [[rpm, N m], ...]}, the torque the "
                              "load takes at each speed")
        if self.motor is not None and self.motor.damping is None:
            raise NotMeasured("the motor has no torque-speed line: state its stall torque and no-load speed, or "
                              "kv_rpm_per_v, resistance_ohm and voltage_v"
                              + (f" ({'; '.join(self.notes)})" if self.notes else ""))

    def span(self):
        """The rotor speeds (rpm) it reaches."""
        if self.curve is not None:
            return max(self.curve[0, 0], 1e-3) / self.ratio, self.curve[-1, 0] / self.ratio
        top = self.motor.no_load_speed * 30 / math.pi / self.ratio
        return 1e-3 * top, top

    def torque(self, rpm):
        """At the rotor's shaft; *ratio* is the drive's turns to one of the rotor."""
        if self.curve is not None:
            return float(np.interp(rpm * self.ratio, *self.curve.T)) * self.ratio
        return self.motor.torque_at_speed(rpm * self.ratio * math.pi / 30) * self.ratio


def _from_kv(spec):
    """A brushless motor's usual figures as the stall torque and no-load speed `motors` reads."""
    if spec.get("kv_rpm_per_v") is None:
        return spec
    try:
        kv, r, volts = (float(spec[k]) for k in ("kv_rpm_per_v", "resistance_ohm", "voltage_v"))
        idle = float(spec.get("no_load_current_a") or 0.0)
        if min(kv, r, volts) <= 0 or idle < 0 or volts / r <= idle:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise NotMeasured("a motor stated by kv_rpm_per_v needs resistance_ohm and voltage_v above 0 (and "
                          "no_load_current_a, under the stall current)") from None
    k = 30 / (math.pi * kv)                                            # N m / A and V s / rad alike
    return {"type": "dc", "stall_torque_nm": k * (volts / r - idle), "stall_current_a": volts / r,
            "no_load_current_a": idle, "no_load_speed_rad_s": (volts - r * idle) / k, "voltage_v": volts,
            "source": spec.get("source")}


def match(blade, drive, speed_m_s, density, viscosity, sound, polar_table, mode="propeller", *, ratio=1.0,
          **more):
    """The speed the rotor settles at: where the drive's torque meets the rotor's. *drive*: a motor
    (its figures), or {curve: [[rpm, N m], ...]}: an engine's torque, or for a turbine the torque
    its load takes. *ratio*: turns of the drive to one of the rotor, lossless."""
    _positive(ratio=ratio)
    reader, source = _reader(polar_table), _Drive(drive, ratio, mode)
    low, high = source.span()
    side = 1.0 if mode == "propeller" else -1.0

    def spare(rpm):
        """What is left over to turn it faster."""
        got = solve(blade, rpm, speed_m_s, density, viscosity, sound, reader, mode, **more)
        return side * (source.torque(rpm) - got["torque_nm"])

    grid = np.linspace(max(low, 0.02 * high), high, 25)
    left = [spare(float(g)) for g in grid]
    meets = [float(brentq(spare, a, b, xtol=1e-4 * high)) for a, b, fa, fb in
             zip(grid, grid[1:], left, left[1:]) if fa > 0 >= fb]
    if not meets:
        raise NotMeasured(f"the drive and the rotor do not meet between {grid[0]:.4g} and {high:.4g} rpm: "
                          + ("the rotor takes more than the drive gives at every speed" if left[0] <= 0 else
                             "the rotor would turn faster than the speeds stated"))
    rpm = meets[-1] if mode == "propeller" else meets[0]
    out = solve(blade, rpm, speed_m_s, density, viscosity, sound, reader, mode, **more)
    turned = {"rpm": _r(rpm * ratio, 6), "torque_nm": _r(source.torque(rpm) / ratio)}
    if source.motor is not None:
        got = source.motor.electrical_input(out["torque_nm"] / ratio, rpm * ratio * math.pi / 30)
        if got is None:
            out["warnings"].append("the motor's currents are not stated: its electrical power is NOT MEASURED")
        else:
            turned.update(current_a=_r(got["current_a"]), electrical_w=_r(got["power_w"]),
                          efficiency=_r(out["power_w"] / got["power_w"]) if got["power_w"] > 0 else None)
        out["assumptions"].append(motors.NO_INDUCTANCE)
    if len(meets) > 1:
        out["warnings"].append(f"they meet at more than one speed: {', '.join(f'{m:.4g}' for m in meets)} rpm")
    out["drive"], out["notes"] = turned, source.notes
    return out


# ── the blade of least induced loss ─────────────────────────────────────────

class _NoLift(NotMeasured):
    """No polar where one station works."""


def _best_section(reader, station, re, squeeze, cl):
    """(alpha deg, lift, drag) of the section where it lifts most for its drag, or lifts *cl*."""
    curve = reader.curve(station, re)
    a, lift, drag, ok = reader.alpha, curve[0] * squeeze, curve[1], curve[3] > 0.5
    top, top_at = reader.peak_at(station, re, curve)
    use = ok & (lift > 0) & (a <= (top_at if top is not None else 90.0))
    if not use.any():
        raise _NoLift(f"the polar at {station:.4g} mm, Reynolds {re:.3g}, has no measured lift to design with")
    if cl is None:
        i = np.where(use)[0][np.argmax(lift[use] / drag[use])]
        return float(a[i]), float(lift[i]), float(drag[i])
    i = np.where(use)[0]
    if not lift[i].min() <= cl <= lift[i].max():
        raise NotMeasured(f"the section at {station:.4g} mm, Reynolds {re:.3g}, is measured from lift "
                          f"{lift[i].min():.3g} to {lift[i].max():.3g}: `cl` {cl:g} is not in it")
    order = i[np.argsort(lift[i])]
    alpha = float(np.interp(cl, lift[order], a[order]))
    return alpha, float(cl), float(np.interp(alpha, a, drag))


def design(rpm, speed_m_s, tip_mm, hub_mm, count, density, viscosity, sound, polar_table, *, thrust_n=None,
           power_w=None, cl=None, mode="propeller", coords=None, stations=17, **more):
    """The blade that gives *thrust_n* (or takes, for a turbine gives, *power_w*) with the least
    power lost to the wake: chord and pitch at each radius, each section where it lifts most for
    its drag or at the stated *cl* (a number, or one a station, hub to tip). The answer's `check`
    is `solve` run on what it designed."""
    _positive(rpm=rpm, tip_mm=tip_mm, density=density, viscosity=viscosity)
    if (thrust_n is None) == (power_w is None):
        raise NotMeasured("state exactly one of `thrust_n` and `power_w`")
    _positive(**({"thrust_n": thrust_n} if power_w is None else {"power_w": power_w}))
    if mode not in MODES or not 0 < hub_mm < tip_mm or count < 1 or stations < 5:
        raise NotMeasured("`mode` is propeller or turbine, `hub_mm` a radius under `tip_mm`, `count` 1 or more, "
                          "`stations` 5 or more")
    if speed_m_s < 0 or (mode == "turbine" and speed_m_s == 0):
        raise NotMeasured("`speed_m_s` is 0 or more, and above 0 for a turbine")
    reader, side = _reader(polar_table), 1.0 if mode == "propeller" else -1.0
    v, spin, tip, hub = float(speed_m_s), rpm * math.pi / 30, tip_mm * 1e-3, hub_mm * 1e-3
    r = (hub + tip) / 2 - (tip - hub) / 2 * np.cos(np.linspace(0, math.pi, stations))
    r[-1] = tip - 1e-6 * tip                                    # the loss is nought at the tip itself
    wants = np.full(stations, np.nan) if cl is None else np.broadcast_to(np.asarray(cl, float), (stations,))
    section = np.tile([4.0, 0.7, 0.01], (stations, 1))
    fine = hub + (tip - hub) * (np.arange(2000) + 0.5) / 2000
    weights = np.full(2000, (tip - hub) / 2000)

    def flow(wake, r, slip):
        """Betz's wake moving at *wake*: angle, bound circulation of all blades, relative speed."""
        phi = np.arctan2(v + side * wake / 2, spin * r)
        sine = math.sin(math.atan2(v + side * wake / 2, spin * tip))
        f = 2 / math.pi * np.arccos(np.exp(-count / 2 * (1 - r / tip) / sine))
        s, c = np.sin(phi), np.cos(phi)
        whole = 2 * math.pi * r * f * wake * s * c
        return phi, whole, (v + side * wake / 2 * c * c * (1 - side * slip * s / c)) / s

    def totals(wake):
        slip = np.interp(fine, r, section[:, 2] / section[:, 1])
        phi, whole, w = flow(wake, fine, slip)
        s, c = np.sin(phi), np.cos(phi)
        force = density * w * whole
        return ((force * (c - side * slip * s)) @ weights,
                spin * (force * fine * (s + side * slip * c)) @ weights)

    aim, which = (thrust_n, 0) if power_w is None else (power_w, 1)
    wake = None
    for _ in range(40):
        most = 1.0 * v if side < 0 else max(v, 1.0)
        if side > 0:
            while totals(most)[which] < aim and most < 1e4:
                most *= 2
            if totals(most)[which] < aim:
                raise NotMeasured("no wake gives that: the thrust or power is beyond this disc at this speed")
        else:
            tried = np.linspace(1e-6, 1, 200) * v
            gives = [totals(t)[which] for t in tried]
            most = float(tried[int(np.argmax(gives))])
            if max(gives) < aim:
                raise NotMeasured(f"a turbine of this size with these sections gives at most {max(gives):.4g} "
                                  f"{'N' if which == 0 else 'W'} in this stream")
        new = brentq(lambda x: totals(x)[which] - aim, 1e-9 * max(v, 1.0), most, xtol=1e-12, rtol=1e-10)
        phi, whole, w = flow(new, r, section[:, 2] / section[:, 1])
        fresh, lost = section.copy(), {}
        for i in range(stations):
            here = min(i, stations - 2)                          # at the tip there is no chord: its neighbour's
            chord = 2 * whole[here] / count / (w[here] * section[here, 1])
            mach = 0.0 if sound is None or reader.mach > 0 else min(w[i] / sound, MACH_MOST)
            try:
                fresh[i] = _best_section(reader, r[i] * 1e3, max(w[i] * chord * density / viscosity, 1e3),
                                         1 / math.sqrt(1 - mach ** 2), None if np.isnan(wants[i]) else float(wants[i]))
            except _NoLift as exc:
                lost[i] = exc
        found = [i for i in range(stations) if i not in lost]
        if not found:
            raise lost[0]
        for i in lost:                                           # its neighbour's angle and lift
            fresh[i] = fresh[min(found, key=lambda j: abs(j - i))]
        still = (wake is not None and abs(new / wake - 1) < 1e-6 and np.abs(fresh - section).max() < 1e-6)
        # sections that swing between two neighbours of one flat best are drawn together
        section, wake = (fresh if wake is None or cl is not None else (section + fresh) / 2), new
        if still:
            break
    warnings = [] if still or np.abs(fresh - section).max() < 0.3 else [
        "NOT CONVERGED: the sections' best angles were still changing"]
    if lost:
        warnings.append(f"{len(lost)} of {stations} stations (radius {', '.join(f'{r[i] * 1e3:.4g}' for i in lost)} mm) have a "
                        "Reynolds number outside the sections' polars (a chord that narrows to the tip does): they "
                        "are drawn at their neighbour's lift")
    phi, whole, w = flow(wake, r, section[:, 2] / section[:, 1])
    chord = 2 * whole / count / (w * section[:, 1])
    phi_t, whole_t, w_t = flow(wake, np.array([0.99 * tip]), section[-1:, 2] / section[-1:, 1])
    theory = float(chord[-1])
    spare = []
    for i in range(stations):
        at = r[i] * 1e3, max(w[i] * chord[min(i, stations - 2)] * density / viscosity, 1e3)
        top, top_at = reader.peak_at(*at, reader.curve(*at))
        spare.append(None if top is None else top_at - section[i, 0])
    close = [s for s in spare if s is not None and s < 2]
    if close:
        warnings.append(f"{len(close)} of {stations} sections are designed within 2 deg of their highest lift "
                        f"(the least {min(close):.2g} deg): a little more load stalls them; state a lower `cl`")
    chord[-1] = min(2 * whole_t[0] / count / (w_t[0] * section[-1, 1]), chord[-2])
    pitch = np.degrees(phi) + side * section[:, 0]
    r[-1] = tip
    rows = [{"r_mm": _r(r[i] * 1e3, 6), "chord_mm": _r(chord[i] * 1e3), "pitch_deg": _r(pitch[i]), "sweep_mm": 0.0,
             "coords": coords} for i in range(stations)]
    thrust, power = totals(wake)
    blade = Blade(rows, hub_mm, tip_mm, count)
    check = solve(blade, rpm, v, density, viscosity, sound, reader, mode, **more)
    if np.pi * hub < count * chord[0] / 2:
        warnings.append(f"the blades would touch at the hub: {count} chords of {chord[0] * 1e3:.4g} mm around it")
    if abs(theory) < 1e-3 * chord.max():
        warnings.append("the theory's chord is nought at the tip: the last station has the chord of 99 % radius")
    for name, was, now in (("thrust", thrust, check["thrust_n"]), ("power", power, check["power_w"])):
        if abs(now / was - 1) > 0.05:
            warnings.append(f"`solve` gives the designed blade a {name} of {now:.4g} where the design's own is "
                            f"{was:.4g}")
    return {"mode": mode, "stations": rows, "hub_mm": hub_mm, "tip_mm": tip_mm, "count": count,
            "thrust_n": _r(thrust), "power_w": _r(power),
            "efficiency": _r(thrust * v / power) if side > 0 and v > 0 else None,
            "wake_speed_m_s": _r(side * wake),
            "sections": [{"r_mm": _r(r[i] * 1e3), "inflow_deg": _r(math.degrees(phi[i])), "alpha_deg": _r(section[i, 0]),
                          "cl": _r(section[i, 1]), "cd": _r(section[i, 2]),
                          "deg_to_stall": _r(spare[i], 3)} for i in range(stations)],
            "check": {k: check.get(k) for k in ("thrust_n", "power_w", "torque_nm", "efficiency", "figure_of_merit",
                                                "ct", "cp", "rings_outside_polar", "cavitation", "warnings")},
            "assumptions": [*ASSUMPTIONS, "least loss to the wake alone (Betz): strength, noise and how it runs "
                            "away from this one point are not weighed"], "warnings": warnings,
            "drawn": (blade, check)}             # for the page; `lifting` takes it out of the answer
