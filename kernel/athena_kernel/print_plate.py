"""`export` with `format: "print"`: the made bodies turned to print well, set flat on
the bed, spread out so none touch, and written as 3MF files a slicer opens as they are.

No FreeCAD in this file: it works on triangles, so the choice of side, the layout and
the file are tested on any machine (`tests/test_print_plate.py`). `server.py`
(`handle_print_plates`) meshes the bodies and names the flat faces a piece could rest on.

HOW A SIDE IS CHOSEN. Each candidate (the six axes, and each large flat face put down)
is measured on the mesh: the area resting on the bed, the space under faces that lean
out further than the overhang angle (what support would fill), and the height. A
candidate that rests on almost nothing loses; then the least to support wins, then the
most area on the bed, then the lowest. It is geometry only: strength across layers and
which face should look best are not known here, so the caller can name the side (`up`).

A PIECE is one body, or several bodies kept as they stand to each other (`together`: a
hinge printed in place). Units: millimetres, Z up, the bed at z 0.
"""
import math
import zipfile
from xml.sax.saxutils import quoteattr

AXES = (("+z", (0.0, 0.0, 1.0)), ("-z", (0.0, 0.0, -1.0)), ("+x", (1.0, 0.0, 0.0)),
        ("-x", (-1.0, 0.0, 0.0)), ("+y", (0.0, 1.0, 0.0)), ("-y", (0.0, -1.0, 0.0)))
#: Layout choices, each said in the answer. The angle is used only when the person's
#: `overhang_deg` is not stated.
OVERHANG_DEG = 45.0
GAP_MM = 5.0
EDGE_MM = 5.0
#: A triangle this close to the lowest point is on the bed.
ON_BED_MM = 0.02


def unit(v):
    size = math.sqrt(sum(c * c for c in v))
    if not math.isfinite(size) or size < 1e-9:
        raise ValueError("a direction needs a length")
    return tuple(c / size for c in v)


def direction(raw):
    """The body direction that ends up pointing up, from `+x` or [x, y, z]."""
    if isinstance(raw, str):
        text = raw.strip().lower()
        text = text if text[:1] in "+-" else "+" + text
        for label, axis in AXES:
            if label == text:
                return axis
    elif isinstance(raw, (list, tuple)) and len(raw) == 3 and all(
            isinstance(c, (int, float)) and not isinstance(c, bool) for c in raw):
        return unit(raw)
    raise ValueError(f"`up` is one of {', '.join(a for a, _ in AXES)} or [x, y, z], not {raw!r}")


def label(up):
    for name, axis in AXES:
        if sum(a * b for a, b in zip(axis, up)) > 1 - 1e-6:
            return name
    return "[" + ", ".join(f"{c + 0.0:.3g}" for c in up) + "]"


def turning(up):
    """The rotation (three rows) that takes *up* to +Z by the shortest way."""
    x, y, z = up
    if z > 1 - 1e-12:
        return ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    if z < -1 + 1e-12:
        return ((1, 0, 0), (0, -1, 0), (0, 0, -1))
    k = 1 / (1 + z)
    return ((1 - k * x * x, -k * x * y, -x), (-k * x * y, 1 - k * y * y, -y), (x, y, z))


def turn(rows, points):
    (a, b, c), (d, e, f), (g, h, i) = rows
    return [(a * x + b * y + c * z, d * x + e * y + f * z, g * x + h * y + i * z)
            for x, y, z in points]


def measure(points, triangles, up, overhang_deg):
    """What standing with *up* upward means: `bed_mm2`, `support_mm3` (the space under
    what leans out past the angle, down to the bed), `height_mm`."""
    heights = [p[0] * up[0] + p[1] * up[1] + p[2] * up[2] for p in points]
    low = min(heights)
    lean = math.sin(math.radians(overhang_deg)) + 1e-3
    bed = support = 0.0
    for i, j, k in triangles:
        p, q, r = points[i], points[j], points[k]
        ux, uy, uz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
        vx, vy, vz = r[0] - p[0], r[1] - p[1], r[2] - p[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        size = math.sqrt(nx * nx + ny * ny + nz * nz)
        if size < 1e-12:
            continue
        flat = -(nx * up[0] + ny * up[1] + nz * up[2]) / 2     # area seen from below
        if flat <= 0:
            continue
        top = max(heights[i], heights[j], heights[k]) - low
        if top <= ON_BED_MM:
            bed += flat
        elif 2 * flat / size > lean:
            support += flat * ((heights[i] + heights[j] + heights[k]) / 3 - low)
    return {"bed_mm2": bed, "support_mm3": support, "height_mm": max(heights) - low}


def volume(points, triangles):
    total = 0.0
    for i, j, k in triangles:
        (a, b, c), (d, e, f), (g, h, m) = points[i], points[j], points[k]
        total += a * (e * m - f * h) - b * (d * m - f * g) + c * (d * h - e * g)
    return abs(total) / 6


def choose(points, triangles, flats=(), overhang_deg=OVERHANG_DEG):
    """(the direction to point up, its measurements). *flats* are the outward normals of
    faces the piece could rest on."""
    ups = [axis for _, axis in AXES]
    for normal in flats:
        up = tuple(-c for c in unit(normal))
        if all(sum(a * b for a, b in zip(up, seen)) < 1 - 1e-6 for seen in ups):
            ups.append(up)
    rows = [(up, measure(points, triangles, up, overhang_deg)) for up in ups]
    most = max(m["bed_mm2"] for _, m in rows)
    # a fiftieth of the piece's own volume is the least difference in support that counts
    step = max(volume(points, triangles) / 50, 1e-6)
    return min(rows, key=lambda row: (row[1]["bed_mm2"] < most / 20,
                                      round(row[1]["support_mm3"] / step),
                                      -round(row[1]["bed_mm2"], 1),
                                      round(row[1]["height_mm"], 2)))


def _hull(points):
    pts = sorted({(round(x, 4), round(y, 4)) for x, y, _ in points})
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def squared(points):
    """*points* turned about Z so their outline sits squarest to the bed."""
    hull = _hull(points)

    def area(angle):
        c, s = math.cos(angle), math.sin(angle)
        xs = [c * x - s * y for x, y in hull]
        ys = [s * x + c * y for x, y in hull]
        return (max(xs) - min(xs)) * (max(ys) - min(ys))
    best, least = 0.0, area(0.0) * 0.99
    for (x0, y0), (x1, y1) in zip(hull, hull[1:] + hull[:1]):
        angle = -math.atan2(y1 - y0, x1 - x0)
        if area(angle) < least - 1e-9:
            best, least = angle, area(angle)
    if not best:
        return points
    c, s = math.cos(best), math.sin(best)
    return [(c * x - s * y, s * x + c * y, z) for x, y, z in points]


def grounded(points):
    """(*points* with the corner of their box at the origin, the box's size)."""
    low = [min(p[a] for p in points) for a in range(3)]
    high = [max(p[a] for p in points) for a in range(3)]
    return ([(p[0] - low[0], p[1] - low[1], p[2] - low[2]) for p in points],
            tuple(h - q for h, q in zip(high, low)))


def bed_of(raw):
    """(width, depth, height or None) from `[256, 256]` or `[256, 256, 250]`."""
    if raw is None:
        return None
    if (not isinstance(raw, (list, tuple)) or len(raw) not in (2, 3) or not all(
            isinstance(c, (int, float)) and not isinstance(c, bool)
            and math.isfinite(c) and c > 0 for c in raw)):
        raise ValueError(f"`bed_mm` is [width, depth] or [width, depth, height] in mm, "
                         f"not {raw!r}")
    return float(raw[0]), float(raw[1]), float(raw[2]) if len(raw) == 3 else None


def arrange(sizes, bed=None, gap=GAP_MM, edge=EDGE_MM):
    """Lay pieces of *sizes* [(x, y, z)] on as few beds as simple rows give.

    Returns plates, each [(index, x, y, turned, fits)]: the corner of the piece's box,
    whether it was turned a quarter, and whether it fits the bed. With no bed stated
    everything is on one plate, about square. Pieces are centred on a stated bed."""
    if bed is None:
        room = max([math.sqrt(sum((w + gap) * (d + gap) for w, d, _ in sizes)) * 1.1]
                   + [min(w, d) for w, d, _ in sizes])
        wide, deep = max(room, max(max(w, d) for w, d, _ in sizes)), math.inf
    else:
        wide, deep = bed[0] - 2 * edge, bed[1] - 2 * edge
    tol = 1e-6
    boxes = []
    for index, (w, d, h) in enumerate(sizes):
        # the long side along the row, when it goes there
        turned = d > w
        if (d if turned else w) > wide + tol or (w if turned else d) > deep + tol:
            other = not turned
            if (d if other else w) <= wide + tol and (w if other else d) <= deep + tol:
                turned = other
        a, b = (d, w) if turned else (w, d)
        fits = (a <= wide + tol and b <= deep + tol
                and (bed is None or bed[2] is None or h <= bed[2] + tol))
        boxes.append((index, a, b, turned, fits))
    boxes.sort(key=lambda box: (-box[2], -box[1], box[0]))
    plates, alone = [], []
    for index, a, b, turned, fits in boxes:
        if a > wide + tol or b > deep + tol:
            alone.append([(index, 0.0, 0.0, a, b, turned, fits)])
            continue
        for plate in plates:
            row = next((r for r in plate["rows"]
                        if r["x"] + a <= wide + tol and b <= r["d"] + tol), None)
            if row is None and plate["y"] + b <= deep + tol:
                row = {"x": 0.0, "y": plate["y"], "d": b}
                plate["rows"].append(row)
                plate["y"] += b + gap
            if row is not None:
                break
        else:
            plate = {"rows": [{"x": 0.0, "y": 0.0, "d": b}], "y": b + gap, "put": []}
            row = plate["rows"][0]
            plates.append(plate)
        plate["put"].append((index, row["x"], row["y"], a, b, turned, fits))
        row["x"] += a + gap
    out = []
    for put in [p["put"] for p in plates] + alone:
        w = max(x + a for _, x, _, a, _, _, _ in put)
        d = max(y + b for _, _, y, _, b, _, _ in put)
        dx, dy = (edge, edge) if bed is None else ((bed[0] - w) / 2, (bed[1] - d) / 2)
        out.append([(i, x + dx, y + dy, turned, fits) for i, x, y, _, _, turned, fits in put])
    return out


def quarter(points):
    """A quarter turn about Z, the box's corner back at the origin."""
    return grounded([(-y, x, z) for x, y, z in points])[0]


_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats'
          '.org/package/2006/content-types"><Default Extension="rels" ContentType="application/'
          'vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType='
          '"application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.'
         'openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" '
         'Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
         '</Relationships>')


def write_3mf(path, objects):
    """A 3MF of *objects*, each {name, points, triangles, at: (x, y)}, in millimetres:
    one named object each, placed on the plate by its build item."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
             '<metadata name="Application">Intuition CAD</metadata>', "<resources>"]
    for number, item in enumerate(objects, 1):
        lines.append(f'<object id="{number}" type="model" name={quoteattr(item["name"])}>'
                     f'<mesh><vertices>')
        lines += [f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in item["points"]]
        lines.append("</vertices><triangles>")
        lines += [f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in item["triangles"]]
        lines.append("</triangles></mesh></object>")
    lines.append("</resources><build>")
    for number, item in enumerate(objects, 1):
        x, y = item["at"]
        lines.append(f'<item objectid="{number}" transform="1 0 0 0 1 0 0 0 1 '
                     f'{x:.5f} {y:.5f} 0"/>')
    lines.append("</build></model>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", _TYPES)
        out.writestr("_rels/.rels", _RELS)
        out.writestr("3D/3dmodel.model", "\n".join(lines))


def lay_out(pieces, paths, bed=None, ups=None, overhang_deg=None):
    """Turn, arrange and write. *pieces* are {names, points, triangles, flats, closed};
    *paths(n)* names the file of plate n (from 1); *ups* {piece's index: direction}.
    Answers the plates, each with its path and pieces."""
    angle = OVERHANG_DEG if overhang_deg is None else float(overhang_deg)
    laid = []
    for index, piece in enumerate(pieces):
        up = (ups or {}).get(index)
        if up is None:
            up, found = choose(piece["points"], piece["triangles"], piece["flats"], angle)
        else:
            found = measure(piece["points"], piece["triangles"], up, angle)
        points, size = grounded(squared(turn(turning(up), piece["points"])))
        laid.append({"points": points, "size": size, "up": label(up), **found})
    plates = []
    for number, put in enumerate(arrange([p["size"] for p in laid], bed), 1):
        objects, rows = [], []
        for index, x, y, turned, fits in put:
            piece, at = pieces[index], laid[index]
            points = quarter(at["points"]) if turned else at["points"]
            w, d, h = at["size"]
            objects.append({"name": " + ".join(piece["names"]), "points": points,
                            "triangles": piece["triangles"], "at": (x, y)})
            rows.append({"bodies": piece["names"], "up": at["up"], "fits": fits,
                         "at_mm": [round(x, 3), round(y, 3)],
                         "size_mm": [round(c, 3) for c in ((d, w, h) if turned else (w, d, h))],
                         "bed_mm2": round(at["bed_mm2"], 2),
                         "support_mm3": round(at["support_mm3"], 1),
                         "chosen": index not in (ups or {}), "closed": piece["closed"]})
        path = paths(number)
        write_3mf(path, objects)
        plates.append({"path": path, "pieces": rows})
    return {"plates": plates, "overhang_deg": angle, "gap_mm": GAP_MM}
