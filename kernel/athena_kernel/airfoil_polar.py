"""The polar of an airfoil section: `airfoil_solver.py` over angles of attack at one Reynolds
number, kept by its exact inputs, and tables of polars over a span.

    p = polar(coords, 2e5)                   # finds both stalls by itself
    p.rows, p.cl_max, p.alpha_stall, p.warnings
    cl, cd, cm, inside = p.at(3.7)
    t = table([(0, root), (1, tip)], [1e5, 3e5]);  t.at(0.4, 1.8e5, 3.7)
    t = Sections([(0, root), (1, tip)])      # the same, each polar solved when it is first read

An angle that did not converge is a row with `converged` False and no figures. `at` outside what
converged answers with Viterna and Corrigan's stalled section (1982, "Fixed pitch rotor
performance of large horizontal axis wind turbines", NASA CP-2230) and a flat plate, and says
`inside` False: it is there so that an iteration can pass through, not as an answer.

A row's `cp_min` is the least pressure coefficient on the section and `x_cp_min` where it is: a liquid
of pressure p and vapour pressure pv at speed V starts to cavitate there when (p - pv) / (rho V^2 / 2)
is under -cp_min.

No FreeCAD here (`tests/test_airfoil_polar.py`)."""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import airfoil_solver as solver
from . import diskcache

STEP = 1.0                   # degrees between the angles chosen here
HIGHEST, LOWEST = 26.0, -20.0
PAST = 3                     # angles taken past the greatest lift
GIVE_UP = 4                  # angles failing in a row that end a side
REYNOLDS = (3e4, 1e7)        # what the method is made for; COMPARED: where measurements were held against it
COMPARED = 1e5
PLATE = 2.0                  # drag coefficient of a long plate square to the flow
FIGURES = ("cl", "cd", "cd_pressure", "cm", "xtr_upper", "xtr_lower", "cp_min", "x_cp_min", "mach_max")
MAX_KEPT = 200
#: Polars solved side by side; `AI_CAD_POLAR_WORKERS` changes it.
WORKERS = int(os.environ.get("AI_CAD_POLAR_WORKERS") or max(1, min(6, (os.cpu_count() or 2) // 2)))

_KEPT: OrderedDict = OrderedDict()
_SOURCE = []


@dataclass
class Polar:
    reynolds: float
    mach: float
    ncrit: float
    trip: tuple
    rows: list
    cl_max: float = None
    alpha_stall: float = None
    cl_min: float = None
    alpha_stall_negative: float = None
    warnings: list = field(default_factory=list)
    seconds: float = 0.0
    complete: bool = True            # False when the deadline cut it short

    def __post_init__(self):
        good = [r for r in self.rows if r["converged"]]
        self._a = np.array([r["alpha_deg"] for r in good])
        self._v = np.array([[r["cl"], r["cd"], r["cm"]] for r in good]).reshape(-1, 3)
        # an interval between two converged angles that has a failed one in it is not known
        missed = [r["alpha_deg"] for r in self.rows if not r["converged"]]
        self._known = [not any(a < m < b for m in missed) for a, b in zip(self._a[:-1], self._a[1:])]

    def at(self, alpha_deg):
        """(cl, cd, cm, inside) at one angle; outside the converged angles `inside` is False."""
        alpha = (float(alpha_deg) + 180.0) % 360.0 - 180.0
        a = self._a
        if not len(a):
            return (*_plate(alpha), False)
        if a[0] - 1e-9 <= alpha <= a[-1] + 1e-9:
            if len(a) == 1:
                return (*map(float, self._v[0]), True)
            i = int(np.clip(np.searchsorted(a, alpha) - 1, 0, len(a) - 2))
            f = min(1.0, max(0.0, (alpha - a[i]) / (a[i + 1] - a[i])))
            v = self._v[i] + f * (self._v[i + 1] - self._v[i])
            exact = min(f, 1 - f) * (a[i + 1] - a[i]) < 1e-9
            return (*map(float, v), bool(self._known[i] or exact))
        if alpha > a[-1]:
            return (*_stalled(alpha, float(a[-1]), self._v[-1]), False)
        cl, cd, cm = _stalled(-alpha, -float(a[0]), self._v[0] * [-1, 1, -1])
        return -cl, cd, -cm, False

    def lowest_drag(self):
        """The converged row of least drag, or None."""
        return min((r for r in self.rows if r["converged"]), key=lambda r: r["cd"], default=None)

    def best_lift_to_drag(self):
        """The converged row of the greatest cl / cd, or None."""
        return max((r for r in self.rows if r["converged"]), key=lambda r: r["cl"] / r["cd"], default=None)


def _plate(alpha_deg):
    a = math.radians(alpha_deg)
    s, c = math.sin(a), math.cos(a)
    # the push is at the quarter chord at small angles and at the middle square to the flow
    return PLATE * s * c, PLATE * s * s + 0.01, -PLATE * s * abs(s) / 4


def _stalled(alpha, edge, values):
    """Past the last converged angle (positive side): Viterna's formula matched to that angle, or,
    where it is no stall at all, the plate reached gradually."""
    cl, cd, cm = (float(v) for v in values)
    if alpha > 90:
        return _plate(alpha)
    a, e = math.radians(alpha), math.radians(edge)
    plate = _plate(alpha)
    share = max(0.0, 1 - (alpha - edge) / max(90 - edge, 1.0))
    moment = plate[2] + (cm - _plate(edge)[2]) * share
    if edge >= 5:
        se, ce = math.sin(e), math.cos(e)
        lift = (cl - PLATE * se * ce) * se / ce ** 2
        drag = (cd - PLATE * se * se) / ce
        return (PLATE / 2 * math.sin(2 * a) + lift * math.cos(a) ** 2 / math.sin(a),
                max(PLATE * math.sin(a) ** 2 + drag * math.cos(a), cd), moment)
    near = _plate(edge)
    fade = max(0.0, 1 - (alpha - edge) / 20) ** 2
    return plate[0] + (cl - near[0]) * fade, max(plate[1] + (cd - near[1]) * fade, cd), moment


# ── running it ──────────────────────────────────────────────────────────────

class _Run:
    """One section in one stream, remembering every converged layer to start its neighbours from."""

    def __init__(self, coords, stream, trip, deadline, panels):
        self.section = solver.Section(coords, panels)
        self.stream, self.trip, self.deadline = stream, trip, deadline
        self.states, self.results = {}, {}
        self.late = False

    def _stop(self):
        self.late = self.late or (self.deadline is not None and time.monotonic() > self.deadline)
        return self.late

    def _try(self, alpha, start):
        if self._stop():
            return False
        return self._keep(self.section.jump(alpha, self.stream, start, self.trip, stop=self._stop))

    def _keep(self, solved):
        got, state = solved
        if got.converged:
            self.states[got.alpha_deg], self.results[got.alpha_deg] = state, got
        return got.converged

    def _walk(self, alpha, home):
        """From a converged angle to this one, in small steps, keeping what is solved on the way."""
        for solved in self.section.walk(self.states[home], alpha, self.stream, self.trip, stop=self._stop):
            self._keep(solved)
        return alpha in self.results

    def angle(self, alpha, side=0, brief=False):
        """Solve one angle: from the nearest solved neighbour, from nothing, then in small steps.
        *side* +1 or -1 takes only neighbours above or below it; *brief* tries the first only."""
        if alpha in self.results:
            return True
        near = sorted((a for a in self.states if side == 0 or (a - alpha) * side > 0),
                      key=lambda a: abs(a - alpha))
        if near and abs(near[0] - alpha) < 5 and self._try(alpha, self.states[near[0]]):
            return True
        if brief:
            return False
        if side == 0 and self._try(alpha, None):
            return True
        if not near and side == 0:
            near = [a for a in solver.HOMES if self._try(a, None)][:1]
        return bool(near) and self._walk(alpha, near[0])


def _outward(run, angles, wanted, sign):
    """Angles away from the first one, one side (*sign*); `wanted` None ends it once that side's
    stall is behind."""
    failed, tried, past = 0, [], 0
    for alpha in angles:
        if run.late:
            break
        tried.append(alpha)
        failed = 0 if run.angle(alpha, brief=past > 0 and failed > 0) else failed + 1
        lift = [sign * run.results[a].cl for a in tried if a in run.results]
        past = len(lift) - 1 - lift.index(max(lift)) if lift and max(lift) > 0.2 else 0
        if wanted is None and (past >= PAST or failed >= (GIVE_UP if past == 0 else 2)):
            break
    return tried


def _solve(coords, reynolds, mach, alphas, ncrit, trip, deadline, panels):
    run = _Run(coords, solver.Stream(reynolds, mach, ncrit), trip, deadline, panels)
    if alphas is None:
        up = [round(k * STEP, 6) for k in range(int(HIGHEST / STEP) + 1)]
        down = [round(-k * STEP, 6) for k in range(1, int(-LOWEST / STEP) + 1)]
    else:
        given = sorted({round(float(a), 6) for a in alphas})
        first = min(given, key=abs)
        up = [a for a in given if a >= first]
        down = [a for a in given if a < first][::-1]
    asked = _outward(run, up, alphas, 1) + _outward(run, down, alphas, -1)
    # what failed from below may be reached from above
    ends = min(run.results, default=0), max(run.results, default=0)
    for alpha in sorted((a for a in asked if a not in run.results and ends[0] < a < ends[1]), key=abs):
        for side in (1, -1):
            if run.angle(alpha, side):
                break
    if alphas is not None:
        asked = sorted({*up, *down})
    rows = []
    for alpha in sorted(asked):
        got = run.results.get(alpha)
        row = {"alpha_deg": alpha, "converged": got is not None}
        for name in FIGURES:
            row[name] = None if got is None else float(getattr(got, name))
        rows.append(row)
    return {"rows": rows, "complete": not run.late}


def _stall(rows, sign):
    """(greatest cl, its angle) on one side, or (None, None) when it is not a maximum: the next
    angle out was not solved, or there is none."""
    rows = rows if sign > 0 else rows[::-1]
    good = [i for i, r in enumerate(rows) if r["converged"]]
    if not good:
        return None, None
    top = max(good, key=lambda i: sign * rows[i]["cl"])
    if top == 0 or top + 1 >= len(rows) or not (rows[top - 1]["converged"] and rows[top + 1]["converged"]):
        return None, None
    # through the three angles about the greatest
    x = np.array([rows[top + k]["alpha_deg"] for k in (-1, 0, 1)])
    y = np.array([sign * rows[top + k]["cl"] for k in (-1, 0, 1)])
    a, b, c = np.polyfit(x - x[1], y, 2)
    if a >= 0:
        return sign * float(y[1]), float(x[1])
    at = min(max(-b / (2 * a), x[0] - x[1]) if x[0] < x[2] else -b / (2 * a), max(x) - x[1])
    at = max(at, min(x) - x[1])
    return sign * float(a * at * at + b * at + c), float(x[1] + at)


def _angles(values):
    return ", ".join(f"{v:g}" for v in values[:8]) + (" and more" if len(values) > 8 else "")


def _warnings(p):
    say = []
    lost = [r["alpha_deg"] for r in p.rows if not r["converged"]]
    if not p.complete:
        say.append("the time ran out before every angle was solved: the rest have no figures")
    if lost and p.complete:
        say.append(f"not converged at {_angles(lost)} deg: no figures there (at low Reynolds numbers the "
                   f"flow often has no steady attached state at such angles; elsewhere it is past stall)")
    if not REYNOLDS[0] <= p.reynolds <= REYNOLDS[1]:
        say.append(f"Reynolds number {p.reynolds:.3g} is outside 30,000 to 10 million, the range the "
                   f"method was made for")
    elif p.reynolds < 3e5:
        say.append("at this Reynolds number long laminar bubbles decide the drag. Against measurements of "
                   "one section at 100,000 and 200,000, before stall, drag was mostly 5 to 16 % low (at "
                   "worst 10 % high) and lift up to 0.08 high; turbulence and surface finish change it (ncrit)"
                   + ("; below 100,000 nothing was compared" if p.reynolds < COMPARED else ""))
    else:
        say.append("against measurements of three sections at 3 to 9 million, before stall, lift was up to 11 % "
                   "high, and the least drag of a smooth one 10 to 20 % low (within 7 % where transition "
                   "was fixed)" + ("; between 200,000 and 3 million only the greatest lift was compared"
                                   if p.reynolds < 2.9e6 else ""))
    if p.cl_max is not None:
        say.append(f"the greatest lift ({p.cl_max:.2f} at {p.alpha_stall:.1f} deg) is too high: measured ones "
                   f"were mostly 6 to 23 % lower, a thin symmetric section's near a Reynolds number of a "
                   f"million by a third; past it the flow is unsteady and three-dimensional, so those rows "
                   f"are a trend only")
    elif any(r["converged"] for r in p.rows):
        top = max((r for r in p.rows if r["converged"]), key=lambda r: r["cl"])
        say.append(f"no greatest lift was found: the highest solved is {top['cl']:.2f} at "
                   f"{top['alpha_deg']:g} deg, and it was still rising or the next angle was not solved")
    fast = [r["alpha_deg"] for r in p.rows if r["converged"] and r["mach_max"] > 1]
    if fast:
        say.append(f"the flow is locally faster than sound at {_angles(fast)} deg: shocks are not "
                   f"modelled, so drag is too low and stall too late there")
    if p.mach > 0.6:
        say.append(f"Mach {p.mach:.2f} is high for the Karman-Tsien correction")
    return say


def _source():
    """Changes whenever the solver or this file does, so an old answer is never read back."""
    if not _SOURCE:
        h = hashlib.sha1()
        for f in ("airfoil_solver.py", "airfoil_polar.py"):
            h.update((Path(__file__).resolve().parent / f).read_bytes())
        _SOURCE.append(h.hexdigest())
    return _SOURCE[0]


def _key(p, reynolds, mach, alphas, ncrit, trip, panels):
    return (_source(), hashlib.sha1(np.ascontiguousarray(p, "<f8").tobytes()).hexdigest(), len(p),
            repr(reynolds), repr(mach), alphas, repr(ncrit), trip, int(panels))


def _kept(key):
    got = _KEPT.get(key)
    if got is not None:
        _KEPT.move_to_end(key)
        return got
    hit, got = diskcache.get("airfoil-polar", key)
    if hit:
        _KEPT[key] = got
    return got if hit else None


def _keep(key, got):
    if got["complete"]:
        diskcache.put("airfoil-polar", key, got)
        _KEPT[key] = got
        while len(_KEPT) > MAX_KEPT:
            _KEPT.popitem(last=False)


def _python():
    """This Python as a program that can be started, or None (inside FreeCAD, `sys.executable` is
    FreeCAD and its Python lies beside it)."""
    names = [sys.executable] if "python" in os.path.basename(sys.executable or "").lower() else []
    return next((n for n in names + [os.path.join(sys.prefix, "bin", x) for x in ("python3", "python")]
                 if n and os.path.isfile(n)), None)


def solve_many(cases, deadline=None, panels=solver.PANELS):
    """Solve and keep the polars of *cases* [(coords, reynolds, mach, ncrit, trip)], `WORKERS` at a time,
    each in a process of its own; `polar` then finds them kept. One that fails here is left for `polar`
    to solve or to say why."""
    wait, exe = OrderedDict(), _python()
    for coords, reynolds, mach, ncrit, trip in cases:
        try:
            p = solver.checked(coords)
        except solver.BadSection:
            continue
        key = _key(p, float(reynolds), float(mach), None, float(ncrit), tuple(trip), panels)
        if key not in wait and _kept(key) is None:
            wait[key] = {"coords": p.tolist(), "reynolds": float(reynolds), "mach": float(mach), "ncrit": float(ncrit),
                         "trip": list(trip), "panels": int(panels)}
    if len(wait) < 2 or exe is None or WORKERS < 2:
        return
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1",
           "AI_CAD_RESULT_CACHE": "off"}

    def one(item):
        key, case = item
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left < 1:
            return
        proc = subprocess.Popen([exe, "-I", str(Path(__file__).with_name("polar_host.py"))], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True)
        try:
            said, _ = proc.communicate(json.dumps({**case, "seconds": left}), None if left is None else left + 20)
            return key, json.loads(said)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            return None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    with ThreadPoolExecutor(WORKERS) as pool:
        for got in pool.map(one, list(wait.items())):
            if got is not None:
                _keep(*got)


def polar(coords, reynolds, mach=0.0, alphas=None, ncrit=9.0, trip=(None, None), deadline=None,
          panels=solver.PANELS):
    """The section's `Polar`. *alphas* None goes up and down from 0 until both stalls are behind;
    *trip* (upper, lower) as shares of the chord, None where the layer turns by itself; *deadline*
    a `time.monotonic()` after which what is solved is returned. Raises solver.BadSection for
    coordinates that are not a section and ValueError for a stream that is none."""
    reynolds, mach, ncrit = float(reynolds), float(mach), float(ncrit)
    if not (math.isfinite(reynolds) and reynolds > 1000):
        raise ValueError(f"a section's Reynolds number must be above 1000, not {reynolds:g}")
    if not 0 <= mach < 0.9:
        raise ValueError(f"the Mach number must be from 0 to below 0.9, not {mach:g}")
    if not 1 <= ncrit <= 15:
        raise ValueError(f"ncrit is from 1 (very turbulent air) to 15 (still air), not {ncrit:g}")
    trip = tuple(None if t is None else float(t) for t in trip)
    if len(trip) != 2 or any(t is not None and not 0 < t <= 1 for t in trip):
        raise ValueError("trip is (upper, lower), each None or a share of the chord from 0 to 1")
    if alphas is not None:
        alphas = tuple(sorted({round(float(a), 6) for a in alphas}))
        if not alphas or not all(math.isfinite(a) and abs(a) <= 45 for a in alphas):
            raise ValueError("alphas are angles in degrees, within 45 either way")
    p = solver.checked(coords)
    key = _key(p, reynolds, mach, alphas, ncrit, trip, panels)
    began = time.monotonic()
    got = _kept(key)
    if got is None:
        got = _solve(p, reynolds, mach, alphas, ncrit, trip, deadline, int(panels))
        _keep(key, got)
    out = Polar(reynolds, mach, ncrit, trip, [dict(r) for r in got["rows"]], complete=got["complete"],
                seconds=time.monotonic() - began)
    out.cl_max, out.alpha_stall = _stall(out.rows, 1)
    out.cl_min, out.alpha_stall_negative = _stall(out.rows, -1)
    out.warnings = _warnings(out)
    return out


# ── over a span ─────────────────────────────────────────────────────────────

class PolarTable:
    """Polars at a few stations and Reynolds numbers, read between them. `station` is in whatever
    unit the table was made with; beyond the first or last the nearest section is read. `mach` is the
    one the polars were made at, so that a reader does not correct for it again."""

    def __init__(self, stations, reynolds, polars, mach=0.0):
        self.stations, self.reynolds, self.polars, self.mach = stations, reynolds, polars, mach
        self._log = np.log(reynolds)

    @staticmethod
    def _place(values, x):
        """(first, second, share of the second, whether x is among the values)."""
        if len(values) == 1:
            return 0, 0, 0.0, True
        i = int(np.clip(np.searchsorted(values, x) - 1, 0, len(values) - 2))
        f = (x - values[i]) / (values[i + 1] - values[i])
        return i, i + 1, float(min(1, max(0, f))), bool(-1e-6 <= f <= 1 + 1e-6)

    def nodes(self, re):
        """([(a Reynolds number polars were made at, its share)], whether *re* is in the table). Between
        two of them everything here is straight in log Re, so a reader that samples these samples all."""
        log = math.log(max(float(re), 1.0))
        r0, r1, fr, held = self._place(self._log, log)
        if len(self.reynolds) == 1:
            held = abs(log - self._log[0]) < 0.1               # one polar stands for 10 % either way
        return [(self.reynolds[r], w) for r, w in ((r0, 1 - fr), (r1, fr)) if w > 0], held

    def _polar(self, s, re):
        return self.polars[s][self.reynolds.index(re)]

    def _corners(self, station, re):
        s0, s1, fs, _ = self._place(self.stations, float(station))
        nodes, held = self.nodes(re)
        return [(self._polar(s, r), ws * wr) for s, ws in ((s0, 1 - fs), (s1, fs))
                for r, wr in nodes if ws * wr > 0], held

    def at(self, station, re, alpha_deg):
        """(cl, cd, cm, inside). `inside` is False where any polar used was outside its converged
        angles, or the Reynolds number is outside the table (the nearest polar is then read)."""
        corners, held = self._corners(station, re)
        got = [(p.at(alpha_deg), w) for p, w in corners]
        return (*(sum(v[k] * w for v, w in got) for k in range(3)), held and all(v[3] for v, _ in got))

    def cl_max(self, station, re):
        """The greatest lift there, or None when a polar used did not reach one."""
        corners, _ = self._corners(station, re)
        if any(p.cl_max is None for p, _ in corners):
            return None
        return sum(p.cl_max * w for p, w in corners)

    def stalls(self, station, re, sign=1):
        """The angles at which the polars read there lift most (*sign* -1: least), or None when one of
        them did not reach it. The highest lift of what is read between them lies among these."""
        angles = [p.alpha_stall if sign > 0 else p.alpha_stall_negative for p, _ in self._corners(station, re)[0]]
        return None if None in angles else angles

    def made(self):
        """[(station, polar)] of every polar there is."""
        return [(s, p) for s, row in zip(self.stations, self.polars) for p in row]

    @property
    def warnings(self):
        """Every polar's warnings, each once, with the cases it was said of."""
        said = OrderedDict()
        for s, p in self.made():
            for w in p.warnings:
                said.setdefault(w, []).append(f"station {s:g}, Re {p.reynolds:.3g}")
        return [f"{w} [{'; '.join(at[:3])}{'; ...' if len(at) > 3 else ''}]" for w, at in said.items()]


class Sections(PolarTable):
    """A `PolarTable` over all the Reynolds numbers the method is made for, whose polars are solved
    when one is first read: a wing's or a rotor's strips say which they need, and no two calls
    solve one twice (`polar` keeps them). The Reynolds numbers are powers of `RATIO`, the same for
    every speed, so that a sweep of speeds reads the same polars."""

    RATIO = 1.6

    def __init__(self, sections, mach=0.0, ncrit=9.0, trip=(None, None), deadline=None):
        self.stations, self.coords = _stations(sections)
        self.mach, self.ncrit, self.trip, self.deadline = float(mach), ncrit, trip, deadline
        self._solved = {}

    def nodes(self, re):
        re, held = float(re), REYNOLDS[0] <= re <= REYNOLDS[1]
        re = min(max(re, REYNOLDS[0]), REYNOLDS[1])
        k = math.floor(math.log(re) / math.log(self.RATIO))
        a, b = (min(max(float(f"{self.RATIO ** n:.6g}"), REYNOLDS[0]), REYNOLDS[1]) for n in (k, k + 1))
        share = math.log(re / a) / math.log(b / a)
        return [(r, w) for r, w in ((a, 1 - share), (b, share)) if w > 1e-4], held

    def prepare(self, wanted):
        """Solve side by side the polars that reading [(station, Reynolds number)] will need."""
        need = OrderedDict()
        for station, re in wanted:
            s0, s1, share, _ = self._place(self.stations, float(station))
            for s, w in ((s0, 1 - share), (s1, share)):
                for r, _ in self.nodes(re)[0] if w > 0 else ():
                    if (s, r) not in self._solved:
                        need[s, r] = True
        if len(need) > 1:
            solve_many([(self.coords[s], r, self.mach, self.ncrit, self.trip) for s, r in need], self.deadline)

    def _polar(self, s, re):
        if (s, re) not in self._solved:
            self._solved[s, re] = polar(self.coords[s], re, self.mach, None, self.ncrit, self.trip, self.deadline)
        return self._solved[s, re]

    def made(self):
        return [(self.stations[s], p) for (s, _), p in sorted(self._solved.items())]


def _stations(sections):
    pairs = [s if isinstance(s, (tuple, list)) and len(s) == 2 and np.ndim(s[0]) == 0 else (float(i), s)
             for i, s in enumerate(sections)]
    stations = [float(s) for s, _ in pairs]
    if not pairs:
        raise ValueError("a table needs at least one section")
    if any(b <= a for a, b in zip(stations[:-1], stations[1:])):
        raise ValueError("a table's stations must rise from one to the next")
    return stations, [c for _, c in pairs]


def table(sections, reynolds, mach=0.0, ncrit=9.0, trip=(None, None), alphas=None, deadline=None):
    """Polars of *sections* ([coords] or [(station, coords)], stations rising, in the unit they will
    be asked for in; bare ones are numbered from 0) at each of *reynolds*. The same section twice is solved once."""
    stations, shapes = _stations(sections)
    res = sorted({float(r) for r in reynolds})
    if not res:
        raise ValueError("a table needs at least one Reynolds number")
    polars = [[polar(c, r, mach, alphas, ncrit, trip, deadline) for r in res] for c in shapes]
    return PolarTable(stations, res, polars, float(mach))
