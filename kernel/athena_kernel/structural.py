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
