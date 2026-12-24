"""Springs, dampers and travel stops, at joints and between two points
(docs/sim/dynamics.md, "Springs").

No FreeCAD and nothing of the kernel's: `motion.py` and `mechanics.statics` read
the argument with it, and `dyn_engine.py` (which runs in a process of its own)
loads it by path.

One SPRUNG JOINT is the spring, damper and stops between the two parts a joint
joins, along (about) its axis. With q the joint's value (deg, or mm), x = q -
free_at and q' its speed, everything is the PUSH TOWARD +AXIS on the moving
part (N*m, or N):

    spring   preload - stiffness x      (or preload - curve(x))
    damper   - c q'                     c = damping_compression while q rises,
                                        damping_extension while it falls
    stop     - stop_stiffness (q - stop_high) above the high stop, and the same
             the other way below the low one. With no stop_stiffness the stop is
             rigid: a limit of the joint.
    force    "=formula" of travel (x), speed (q'), t and u, in place of the
             stiffness or curve: the push it adds to `preload`.

One POINT SPRING (`between`: two ends, each a point of a body or of the ground) is the
same with q the LENGTH between the ends, mm, and the push the force on each end AWAY
from the other, N. `damping_compression` / `_extension` are then its damper's while it
shortens / lengthens (kept below as the joint's are: by whether q falls or rises).
"""
import math

FIELDS = ("stiffness", "free_at", "preload", "damping", "damping_compression", "damping_extension",
          "stop_low", "stop_high", "stop_stiffness", "curve", "force", "u", "source")
_NONNEG = ("stiffness", "damping", "damping_compression", "damping_extension")
#: The names a `force` formula reads. `length` is a point spring's.
NAMES = ("travel", "speed", "t", "u", "length")


def _ce():
    """`coupled_expr`, also when this file was loaded by path (the dynamics engine)."""
    try:
        from . import coupled_expr
        return coupled_expr
    except ImportError:
        import importlib.util
        import os
        import sys
        name = "athena_coupled_expr"
        if name not in sys.modules:
            spec = importlib.util.spec_from_file_location(
                name, os.path.join(os.path.dirname(os.path.abspath(__file__)), "coupled_expr.py"))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        return sys.modules[name]


class Law:
    """A `force` formula, with what `hyst` and `lag` in it remember over one run."""

    def __init__(self, key, text):
        ce = _ce()
        self.f = ce.Formula(text, f"springs[{key}].force")
        stray = [ce.said(p) for p in (*self.f.names, *self.f.before)
                 if len(p) != 1 or p[0] not in NAMES]
        if self.f.before or stray:
            raise ValueError(f"`springs[{key}].force` reads {', '.join(NAMES)} (not `last`); "
                             f"{', '.join(stray)} is not one. What another simulation has comes in "
                             f"through `u`")
        self.memory = {}

    def __call__(self, travel, speed=0.0, t=0.0, u=0.0, length=None):
        given = {("travel",): travel, ("speed",): speed, ("t",): t, ("u",): u,
                 ("length",): travel if length is None else length}
        return self.f.value(given.__getitem__, None, self.memory)


def units(slide):
    return ({"travel": "mm", "force": "N", "stiffness": "N/mm", "damping": "N*s/mm"} if slide else
            {"travel": "deg", "force": "N*m", "stiffness": "N*m/deg", "damping": "N*m*s/deg"})


def work_factor(slide):
    """Joules per (N or N*m of push) x (mm or deg of travel)."""
    return 1e-3 if slide else math.pi / 180


def _number(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"`{what}` must be a number")
    try:
        out = float(v)
    except ValueError:
        raise ValueError(f"`{what}` must be a number") from None
    if not math.isfinite(out):
        raise ValueError(f"`{what}` must be a finite number")
    return out


def _ends(key, raw, bodies):
    """`between` as given -> two of {body (None: the ground), at}."""
    say = (f"`springs[{key}].between` is two ends, each {{body, at}} or {{at}} for the ground, "
           f"`at` [x, y, z] mm as built")
    if not isinstance(raw, list) or len(raw) != 2 or not all(isinstance(e, dict) for e in raw):
        raise ValueError(say)
    out = []
    for e in raw:
        at = e.get("at")
        if set(e) - {"body", "at"} or not isinstance(at, (list, tuple)) or len(at) != 3:
            raise ValueError(say)
        body = e.get("body")
        if body is not None and body not in (bodies or ()):
            raise ValueError(f"`springs[{key}].between` names the body {body!r}; the bodies are "
                             f"{sorted(bodies or ()) or 'none'}")
        out.append({"body": body, "at": [_number(v, f"springs[{key}].between.at") for v in at]})
    if math.dist(out[0]["at"], out[1]["at"]) < 1e-6:
        raise ValueError(f"`springs[{key}].between`: its ends are one point as built, so it has no "
                         f"direction")
    if out[0]["body"] is None and out[1]["body"] is None:
        raise ValueError(f"`springs[{key}].between`: both ends are the ground")
    return out


def read(raw, joints, tag, bodies=None):
    """`springs` as given -> {key: spring}. *joints* {name: record}; *tag*(source, what) keeps a
    figure's source. A key is a revolute or slider joint's name, or "<name>:turn" / "<name>:slide"
    of a cylindrical one; or any other name for a spring with `between`, two points on *bodies*."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("`springs` is {joint: {" + ", ".join(FIELDS) + "}} or {name: {between, ...}}")
    out = {}
    for key, spec in raw.items():
        name, _, part = str(key).partition(":")
        between = isinstance(spec, dict) and "between" in spec
        if between:
            if name in joints or "." in str(key):
                raise ValueError(f"`springs[{key}]`: a spring between two points takes a name of its "
                                 f"own, not a joint's")
            ends, motion = _ends(key, spec["between"], bodies), None
            spec = {k: v for k, v in spec.items() if k != "between"}
        elif name not in joints:
            raise ValueError(f"`springs` names {key!r}, which is not a joint. The joints are "
                             f"{sorted(joints) or 'none'}. A spring between two points states "
                             f"`between`")
        else:
            motion = joints[name]["motion"]
            if motion == "cylindrical" and part not in ("turn", "slide"):
                raise ValueError(f"`springs[{key}]`: a cylindrical joint turns and slides: say "
                                 f"\"{name}:turn\" or \"{name}:slide\"")
            if motion not in ("revolute", "slider", "cylindrical") or (part and motion != "cylindrical"):
                raise ValueError(f"`springs[{key}]`: a spring goes on a revolute, slider or cylindrical "
                                 f"joint, and {name!r} is {motion}")
        if not isinstance(spec, dict):
            raise ValueError(f"`springs[{key}]` is {{{', '.join(FIELDS)}}}")
        stray = sorted(set(spec) - set(FIELDS))
        if stray:
            raise ValueError(f"`springs[{key}]` has no field {stray[0]!r}; its fields are "
                             f"{', '.join(FIELDS)}")
        slide = between or motion == "slider" or part == "slide"
        u = units(slide)
        got = {}
        for field in FIELDS:
            v = spec.get(field)
            if v is None or field == "source":
                continue
            if field == "force":
                if not _ce().is_formula(v):
                    raise ValueError(f"`springs[{key}].force` is a formula starting with =, of "
                                     f"{', '.join(NAMES)}: the push ({u['force']}) it adds to `preload`")
                Law(key, v)
                tag(spec.get("source"), f"the force law of the spring on {key}")
                got[field] = v
                continue
            if field == "u" and _ce().is_formula(v):
                raise ValueError(f"`springs[{key}].u` is a number here; a formula of it is for "
                                 f"`simulate(\"coupled\")`, in its `motion`")
            source = spec.get("source")
            if isinstance(v, dict):
                if set(v) - {"value", "source"}:
                    raise ValueError(f"`springs[{key}].{field}` is a number or {{value, source}}")
                source, v = v.get("source", source), v.get("value")
            label = f"springs[{key}].{field}"
            if field == "curve":
                if not isinstance(v, list) or len(v) < 2 or not all(
                        isinstance(p, (list, tuple)) and len(p) == 2 for p in v):
                    raise ValueError(f"`{label}` is [[travel, force], ...], two points or more, the "
                                     f"travel rising: travel = the joint's value - free_at ({u['travel']}), "
                                     f"force = what the spring resists with ({u['force']})")
                v = [[_number(a, label), _number(b, label)] for a, b in v]
                if any(b[0] <= a[0] for a, b in zip(v, v[1:])):
                    raise ValueError(f"`{label}`: the travel must rise from point to point")
            else:
                v = _number(v, label)
                if field in _NONNEG and v < 0:
                    raise ValueError(f"`{label}` must be 0 or more")
                if field == "stop_stiffness" and v <= 0:
                    raise ValueError(f"`{label}` must be above 0 (leave it out for a rigid stop)")
            tag(source, f"the {field} of the spring on {key}")
            got[field] = v
        if "curve" in got and "stiffness" in got:
            raise ValueError(f"`springs[{key}]`: give `stiffness` or `curve`, not both")
        if "force" in got and ("curve" in got or "stiffness" in got):
            raise ValueError(f"`springs[{key}]`: a `force` law stands in place of `stiffness` and "
                             f"`curve`")
        lo, hi = got.get("stop_low"), got.get("stop_high")
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError(f"`springs[{key}]`: stop_low must be below stop_high")
        if "stop_stiffness" in got and lo is None and hi is None:
            raise ValueError(f"`springs[{key}]`: `stop_stiffness` with no stop_low or stop_high")
        if not set(got) - {"free_at", "u"}:
            raise ValueError(f"`springs[{key}]` states no spring, damper or stop")
        both = got.get("damping", 0.0)
        out[key] = {"joint": name, "slide": slide, "stiffness": got.get("stiffness", 0.0),
                    "free_at": got.get("free_at", 0.0), "preload": got.get("preload", 0.0),
                    "curve": got.get("curve"), "force": got.get("force"), "u": got.get("u", 0.0),
                    "damping_compression": got.get("damping_compression", both),
                    "damping_extension": got.get("damping_extension", both),
                    "stop_low": lo, "stop_high": hi, "stop_stiffness": got.get("stop_stiffness")}
        if between:
            built = math.dist(ends[0]["at"], ends[1]["at"])
            out[key].update(
                joint=str(key), between=ends, built_mm=built,
                free_at=got.get("free_at", built),
                # kept by whether the length rises or falls, as a joint's are by its value
                damping_compression=got.get("damping_extension", both),
                damping_extension=got.get("damping_compression", both))
    return out


def words(key, s):
    """The spring in a sentence, with its units."""
    u = units(s["slide"])
    said = []
    if s["stiffness"]:
        said.append(f"stiffness {s['stiffness']:g} {u['stiffness']}")
    if s["curve"]:
        said.append(f"a force curve of {len(s['curve'])} points")
    if s.get("force"):
        said.append(f"a force of {s['force']!r}" + (f" with u = {s['u']:g}" if s.get("u") else ""))
    if s["stiffness"] or s["curve"] or s.get("force") or s.get("between"):
        said.append(f"free at {s['free_at']:g} {u['travel']}" + (
            " long" + (" (its length as built)" if s["free_at"] == s["built_mm"] else
                       f" ({s['built_mm']:g} mm as built)") if s.get("between") else ""))
    if s["preload"]:
        said.append(f"preload {s['preload']:g} {u['force']}")
    dc, de = s["damping_compression"], s["damping_extension"]
    if dc or de:
        rises, falls = ("lengthening", "shortening") if s.get("between") else ("rising", "falling")
        said.append(f"damping {dc:g} {u['damping']}" if dc == de else
                    f"damping {dc:g} {rises}, {de:g} {falls} ({u['damping']})")
    for end in ("low", "high"):
        if s[f"stop_{end}"] is not None:
            kind = (f"stop of {s['stop_stiffness']:g} {u['stiffness']}" if s["stop_stiffness"]
                    else "rigid stop")
            said.append(f"{end} {kind} at {s[f'stop_{end}']:g} {u['travel']}")
    return f"{key}: " + ", ".join(said)


def _curve(points, x):
    """(force, its integral from the first point) at travel *x*; the end's force beyond the ends."""
    if x <= points[0][0]:
        return points[0][1], points[0][1] * (x - points[0][0])
    area = 0.0
    for (a, u), (b, v) in zip(points, points[1:]):
        if x <= b:
            f = u + (v - u) * (x - a) / (b - a)
            return f, area + (u + f) / 2 * (x - a)
        area += (u + v) / 2 * (b - a)
    return points[-1][1], area + points[-1][1] * (x - points[-1][0])


def push(s, q, law=None, speed=0.0, t=0.0, u=None):
    """The spring's push toward +axis at joint value (or length) *q*, without damper or stop.
    *law* is its `force` formula's `Law`, where it has one."""
    x = q - s["free_at"]
    if s.get("force"):
        return s["preload"] + law(x, speed, t, s["u"] if u is None else u, q)
    resist = _curve(s["curve"], x)[0] if s["curve"] else s["stiffness"] * x
    return s["preload"] - resist


def past(s, q):
    """How far *q* is beyond a stop, signed (+ above the high one, - below the low one)."""
    if s["stop_high"] is not None and q > s["stop_high"]:
        return q - s["stop_high"]
    if s["stop_low"] is not None and q < s["stop_low"]:
        return q - s["stop_low"]
    return 0.0


def stop_push(s, q):
    """An elastic stop's push; a rigid stop's is the engine's constraint, 0 here."""
    return -s["stop_stiffness"] * past(s, q) if s["stop_stiffness"] else 0.0


def stored(s, q, spring=True, stop=True):
    """The energy in the spring and its elastic stop at *q*, J."""
    out, x = 0.0, q - s["free_at"]
    if spring:
        resist = _curve(s["curve"], x)[1] if s["curve"] else s["stiffness"] * x * x / 2
        out += resist - s["preload"] * x
    if stop and s["stop_stiffness"]:
        out += s["stop_stiffness"] * past(s, q) ** 2 / 2
    return out * work_factor(s["slide"])


def at_rest(s, key, q, steps=64):
    """(push, stored energy J) at rest at *q*, stops included. A `force` law is asked at speed 0
    and t = 0, with nothing remembered, and its energy is its integral from free_at (Simpson)."""
    if not s.get("force"):
        return push(s, q) + stop_push(s, q), stored(s, q)

    def law(x):
        return Law(key, s["force"])(x, 0.0, 0.0, s["u"], x + s["free_at"])

    x = q - s["free_at"]
    h = x / steps
    area = h / 3 * (law(0.0) + law(x) + sum((4 if i % 2 else 2) * law(i * h) for i in range(1, steps)))
    return (s["preload"] + law(x) + stop_push(s, q),
            stored(s, q) - area * work_factor(s["slide"]))


def off_curve(s, low, high):
    """Words when the travel from *low* to *high* left the stated curve, else None."""
    if not s["curve"]:
        return None
    a, b = s["curve"][0][0], s["curve"][-1][0]
    if low - s["free_at"] >= a - 1e-9 and high - s["free_at"] <= b + 1e-9:
        return None
    return (f"the travel ran from {low - s['free_at']:.4g} to {high - s['free_at']:.4g}, outside its "
            f"curve ({a:g} to {b:g}), where the end's force was held")


# ── where it settles ────────────────────────────────────────────────────────

def _cholesky(a):
    """The lower factor of *a*, or None when it is not positive definite."""
    n = len(a)
    low = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            v = a[i][j] - sum(low[i][k] * low[j][k] for k in range(j))
            if i == j:
                if v <= 0:
                    return None
                low[i][i] = math.sqrt(v)
            else:
                low[i][j] = v / low[j][j]
    return low


def _solve(low, b):
    n = len(b)
    y = [0.0] * n
    for i in range(n):
        y[i] = (b[i] - sum(low[i][k] * y[k] for k in range(i))) / low[i][i]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (y[i] - sum(low[k][i] * x[k] for k in range(i + 1, n))) / low[i][i]
    return x


def settle(evaluate, x0, bounds, tol=1e-10, iterations=200, far=1e5):
    """The least of a potential energy near *x0*. *evaluate*(x) -> (V, dV/dx); *bounds* [(low,
    high)], None where there is none. Projected Newton with a line search, so it goes downhill to
    a STABLE rest. Returns {x, found, stable (None: neutral), residual, iterations, why}."""
    n = len(x0)

    def inside(x):
        return [min(max(v, -math.inf if lo is None else lo), math.inf if hi is None else hi)
                for v, (lo, hi) in zip(x, bounds)]

    def free(x, g):
        return [i for i, (v, (lo, hi)) in enumerate(zip(x, bounds))
                if not (lo is not None and v <= lo and g[i] > 0) and
                not (hi is not None and v >= hi and g[i] < 0)]

    def hessian(x, g, idx):
        h = 1e-5
        cols = []
        for i in idx:
            y = list(x)
            y[i] += h
            up = evaluate(y)[1]
            y[i] -= 2 * h
            down = evaluate(y)[1]
            cols.append([(up[k] - down[k]) / (2 * h) for k in idx])
        return [[(cols[i][j] + cols[j][i]) / 2 for j in range(len(idx))] for i in range(len(idx))]

    x = inside(list(x0))
    v, g = evaluate(x)
    cap, nudged, stable, why, count = 10.0, False, None, None, 0
    for count in range(1, iterations + 1):
        idx = free(x, g)
        worst = max((abs(g[i]) for i in idx), default=0.0)
        if worst <= tol:
            if not idx:
                stable = True
                break
            h = hessian(x, g, idx)
            scale = max(abs(h[i][i]) for i in range(len(idx)))
            if scale <= tol:
                stable = None               # neutral: it rests wherever it is put
                break
            shifted = [[h[i][j] + (1e-7 * scale if i == j else 0) for j in range(len(idx))]
                       for i in range(len(idx))]
            if _cholesky(shifted):
                stable = True
                break
            if nudged:
                stable = False
                break
            nudged = True                   # on a crest: push it off and go on
            x = inside([a + (1e-2 if i in idx else 0) for i, a in enumerate(x)])
            v, g = evaluate(x)
            continue
        h = hessian(x, g, idx)
        lam, scale = 0.0, max(max(abs(h[i][i]) for i in range(len(idx))), 1e-9)
        while True:
            low = _cholesky([[h[i][j] + (lam if i == j else 0) for j in range(len(idx))]
                             for i in range(len(idx))])
            if low:
                break
            lam = max(2 * lam, 1e-6 * scale)
        d = _solve(low, [-g[i] for i in idx])
        longest = max(abs(a) for a in d)
        capped = longest > cap
        if capped:
            d = [a * cap / longest for a in d]
        t = 1.0
        while True:
            y = list(x)
            for i, a in zip(idx, d):
                y[i] += t * a
            y = inside(y)
            vy, gy = evaluate(y)
            gain = sum(g[i] * (y[i] - x[i]) for i in range(n))
            # downhill by the energy, or, where rounding hides that, by the force
            if vy <= v + 1e-4 * gain or max((abs(gy[i]) for i in free(y, gy)), default=0.0) < worst / 2:
                break
            t /= 2
            if t < 1e-9:
                break
        moved = max(abs(a - b) for a, b in zip(x, y))
        x, v, g = y, vy, gy
        if capped and t == 1.0:
            cap *= 2
        if max(abs(a) for a in x) > far:
            why = "it runs away: nothing (no stiffness, no stop) holds it against the loads"
            break
        if moved < 1e-9:                    # at a corner of a curve or a stop
            stable = True
            break
    else:
        why = f"no rest was found in {iterations} steps"
    idx = free(x, g)
    return {"x": x, "found": why is None, "stable": None if why else stable, "why": why,
            "residual": max((abs(g[i]) for i in idx), default=0.0), "iterations": count}
