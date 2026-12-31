"""What the design page draws of a `simulate("propeller")`: the rotor turning, coloured by the
thrust along each blade.

`remember` holds what the answer was worked out from, without changing the answer and without
ever failing it; `view` turns that into triangles for `viewer/sim_propeller.js`. The surface is
drawn from the solver's own stations, in the way `lifting_build.place_blade` lays a section, and
stands where the built body is (mm, Z up). What the answer says does not hold is not coloured."""
import math

import numpy as np

from . import airfoil_shape, kept_results, model
from .lifting_build import STAMP, place_blade

ROWS, ALONG = 30, 24          # stations along a blade, points along each side of a section
ROUND = 48                    # sides of a drawn hub
PLAIN, HUB = -1.0, -2.0       # values that are no thrust: a blade not coloured, the hub
#: The page's colours (viewer.js RAMP, and the player's grey and streaks), for the key.
RAMP_CSS = ["#2942b8", "#1a9edb", "#4dc775", "#fad438", "#f57826", "#cc1f29"]
PLAIN_CSS, STREAK_CSS = "#9ea8b3", "#3d8cd9"
STACK = 0.25                  # the solver's stations are stacked on the quarter chord


def remember(blade, got, stations, rings, mode, hand="right", where=None, body=None, moved=None):
    """Keep the running point *got* for the page. *stations* and *rings* are the solver's per-ring
    rows (`inside`, `found`; `r_mm`, `width_mm`, `axial_n`), *where* the rotor's axis in the pose's
    world (none: at the origin along z), *moved* how the pose moved *body* from where it is built."""
    try:
        where = where or {"centre_mm": [0, 0, 0], "thrust": [0, 0, 1], "first_blade": [1, 0, 0]}
        centre, thrust, first = (np.array(where[k], float) for k in ("centre_mm", "thrust", "first_blade"))
        if moved is not None:                      # back to where the page shows the design
            import FreeCAD as App
            back = moved.inverse()
            centre = np.array(tuple(back.multVec(App.Vector(*centre))))
            thrust, first = (np.array(tuple(back.Rotation.multVec(App.Vector(*v)))) for v in (thrust, first))
        rows = [{"r_mm": float(s["r_mm"]), "chord_mm": float(s["chord_mm"]), "pitch_deg": float(s["pitch_deg"]),
                 "sweep_mm": float(s.get("sweep_mm") or 0.0), "rake_mm": float(s.get("rake_mm") or 0.0),
                 "coords": np.array(s["coords"], float)} for s in blade.stations]
        obj = model.find_body(body) if body else None
        record = model.stamp_of(obj, STAMP) if obj is not None else None
        record = record if isinstance(record, dict) and record.get("kind") == "blade" else {}
        # a hub is drawn where one is hidden with the body, or the blade was only described
        whole = record.get("hub_mm") if record else (blade.count > 1 if body else True)
        hub = None
        if whole and blade.hub_mm:
            hub = {"r_mm": float(blade.hub_mm), "height_mm": record.get("hub_height_mm"),
                   "bore_mm": record.get("bore_mm")}
        kept_results.keep(
            "propeller", [body] if body else model.body_names(), rows=rows, count=int(blade.count),
            centre=centre.tolist(), thrust_axis=thrust.tolist(), first=first.tolist(), hand=hand or "right",
            mode=mode, hub=hub, built=bool(body), rpm=got["rpm"], thrust_n=got["thrust_n"],
            power_w=got["power_w"], not_held=list(got.get("not_held") or []),
            rings=[{"r_mm": q["r_mm"], "per_mm": q["axial_n"] / q["width_mm"] if q["width_mm"] else 0.0,
                    "good": bool(s.get("inside", True) and s.get("found", True))}
                   for s, q in zip(stations, rings)])
    except Exception:
        pass


def _sections(rows):
    """[ROWS stations from root to tip], each with its section's points laid as `place_blade` wants:
    over the top from the trailing edge to the nose and back underneath."""
    x = airfoil_shape.cosine(ALONG)
    r = np.array([row["r_mm"] for row in rows])
    heights = [airfoil_shape.heights(row["coords"], x) for row in rows]
    at = np.linspace(r[0], r[-1], ROWS)
    def along(values):
        return np.interp(at, r, values)
    figures = {k: along([row[k] for row in rows]) for k in ("chord_mm", "pitch_deg", "sweep_mm", "rake_mm")}
    upper = np.array([along([h[0][i] for h in heights]) for i in range(len(x))]).T
    lower = np.array([along([h[1][i] for h in heights]) for i in range(len(x))]).T
    out = []
    for i in range(ROWS):
        loop = np.concatenate([np.column_stack([x[::-1], upper[i][::-1]]), np.column_stack([x[1:], lower[i][1:]])])
        out.append(({"r_mm": float(at[i]), **{k: float(v[i]) for k, v in figures.items()}}, loop))
    return out


def _blade(got):
    """(points of the first blade in the rotor's own frame, triangles, radius of each point,
    lowest and highest of the root section)."""
    sign = 1.0 if got["mode"] == "propeller" else -1.0
    sections = _sections(got["rows"])
    first = sections[0][0]["r_mm"]
    if got["hub"] and got["hub"]["r_mm"] * 0.9 < first:         # carried in to the hub, as it is built
        sections.insert(0, ({**sections[0][0], "r_mm": got["hub"]["r_mm"] * 0.9}, sections[0][1]))
    loops = [place_blade(row, loop, STACK, sign) for row, loop in sections]
    n = len(loops[0])
    points, radii, tris = [], [], []
    for loop in loops:
        points.extend(loop)
        radii.extend([float(loop[:, 0].mean())] * n)
    for i in range(len(loops) - 1):
        for j in range(n):
            a, b = i * n + j, i * n + (j + 1) % n
            tris += [(a, b, b + n), (a, b + n, a + n)]
    for loop in (loops[0], loops[-1]):              # the ends, closed with their own points
        middle, base = loop.mean(0), len(points)
        points.extend([*loop, middle])
        radii.extend([float(middle[0])] * (n + 1))
        tris += [(base + j, base + (j + 1) % n, base + n) for j in range(n)]
    root = loops[0][:, 2]
    return np.array(points), tris, np.array(radii), (float(root.min()), float(root.max()))


def _hub(hub, low, high):
    """A short cylinder (with its bore) about the axis, level with the blades' roots."""
    outer, inner = hub["r_mm"], (hub["bore_mm"] or 0.0) / 2
    height = hub["height_mm"] or 1.1 * (high - low) + 1.0
    z0, z1 = (low + high) / 2 - height / 2, (low + high) / 2 + height / 2
    points, tris = [], []
    # each face has its own rings, so its edges stay sharp
    for (ra, za), (rb, zb) in (((outer, z0), (outer, z1)), ((outer, z1), (inner, z1)),
                               ((inner, z1), (inner, z0)), ((inner, z0), (outer, z0))):
        base = len(points)
        for k in range(ROUND):
            c, s = math.cos(2 * math.pi * k / ROUND), math.sin(2 * math.pi * k / ROUND)
            points += [(ra * c, ra * s, za), (rb * c, rb * s, zb)]
        for k in range(ROUND):
            a, b = base + 2 * k, base + 2 * ((k + 1) % ROUND)
            tris += [(a, b, b + 1), (a, b + 1, a + 1)]
    return np.array(points, float), tris


def _why(not_held):
    said = " ".join(not_held)
    for word, words in (("CAVITATION", "it cavitates"), ("NOT CONVERGED", "not converged"),
                        ("stalled", "stalled"), ("outside their solved", "outside the solved sections")):
        if word in said:
            return words
    return "see the agent's answer"


def _words(got):
    """The headline: what it does, in one plain line."""
    at = f"{got['rpm']:g} rpm"
    if got["not_held"]:
        return f"Propeller at {at}: {_why(got['not_held'])}, so the thrust is not shown"
    if got["mode"] == "turbine":
        return f"Turbine at {at}: takes {got['power_w']:.3g} W from the stream"
    thrust = got["thrust_n"]
    if thrust <= 0:
        return f"Propeller at {at}: holds the stream back with {-thrust:.3g} N"
    held = thrust / 9.81
    weight = f"{float(f'{held:.2g}'):g} kg" if held >= 1 else f"{float(f'{1000 * held:.2g}'):g} g"
    # "lift" is said only of a rotor that pushes upward
    means = "enough to lift" if got["thrust_axis"][2] > 0.7 else "a push equal to the weight of"
    return f"Thrust {thrust:.3g} N at {at}: {means} {weight}"


def _keys(got, grey, flow):
    """What each colour and shape means."""
    slow = {"label": "Turning much slower than real"}
    if got["not_held"]:
        return [{"colours": [PLAIN_CSS], "label": "Grey blades: the thrust along them can't be trusted here"}, slow]
    colour = "take" if got["mode"] == "turbine" else "push"
    keys = [{"colours": RAMP_CSS, "label": f"Blade colour: blue {colour}s little, red {colour}s hardest"}]
    if grey:
        keys.append({"colours": [PLAIN_CSS], "label": "Grey: no figure for this part of the blade"})
    if flow is not None:
        air = "Blue streaks: the stream going through" if got["mode"] == "turbine" else (
            "Blue streaks: air pushed down" if flow[2] < -0.7 else "Blue streaks: air pushed back")
        keys.append({"colours": [STREAK_CSS], "label": air})
    return keys + [slow]


def _angle(axis, flow):
    """Where to look from: down onto a flat disc, else from ahead and to one side of it."""
    if abs(axis[2]) > 0.7:
        return {"az": -math.pi / 4, "el": 0.7}
    ahead = -flow if flow is not None else axis
    level = np.array([ahead[0], ahead[1], 0.0]) / math.hypot(ahead[0], ahead[1])
    eye = 0.6 * level + 0.8 * np.array([level[1], -level[0], 0.0])
    return {"az": math.atan2(eye[1], eye[0]), "el": 0.45}


def view(got):
    from .sim_views import _b64
    local, tris, radii, (low, high) = _blade(got)
    rings = got["rings"]
    r = np.array([q["r_mm"] for q in rings])
    push = np.array([abs(q["per_mm"]) for q in rings])
    values = np.interp(radii, r, push / max(float(push.max()), 1e-30))
    good = np.array([q["good"] for q in rings])[np.abs(radii[:, None] - r[None, :]).argmin(1)]
    values[~good | (radii < got["rows"][0]["r_mm"] - 1e-6)] = PLAIN
    if got["not_held"]:
        values[:] = PLAIN
    thrust = np.array(got["thrust_axis"], float)
    thrust /= np.linalg.norm(thrust)
    first = np.array(got["first"], float)
    first -= thrust * (first @ thrust)
    first /= np.linalg.norm(first)
    frame = np.column_stack([first, np.cross(thrust, first), thrust])
    centre = np.array(got["centre"], float)
    if got["hand"] == "left":                        # the mirror image, turning the other way
        local = local * [1, -1, 1]

    def world(points):
        return (points @ frame.T + centre).astype(np.float32).ravel().tolist()

    def mesh(points, triangles, shade):
        return {"positions": _b64("f", world(points)), "indices": _b64("I", np.ravel(triangles).tolist()),
                "values": _b64("f", shade.astype(np.float32).tolist())}

    hub = None
    if got["hub"]:
        at, faces = _hub(got["hub"], low, high)
        hub = mesh(at, faces, np.full(len(at), HUB))
    # the fluid goes the way the blades are not pushed; past a turbine it goes the way they are
    way = 1.0 if got["mode"] == "turbine" else -math.copysign(1.0, got["thrust_n"])
    flow = way * thrust if not got["not_held"] else None
    return {"blade": mesh(local, tris, values), "hub": hub, "count": got["count"], "centre": centre.tolist(),
            "axis": thrust.tolist(), "turn": -1 if got["hand"] == "left" else 1,
            "flow": None if flow is None else flow.tolist(),
            "tip_mm": float(got["rows"][-1]["r_mm"]), "hide": got["names"] if got["built"] else [],
            "words": _words(got), "keys": _keys(got, bool((values == PLAIN).any()), flow),
            "view": _angle(thrust, flow)}
