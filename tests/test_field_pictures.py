"""Pictures of solved fields, read back by their colours (docs/sim/pictures.md). No FreeCAD.

A picture can lie by its colours, by a mirrored or swapped axis, by a cut in the wrong place, or
by a scale nobody is told was cut off. Each field here is known at every point, drawn, and the
number is read back off the finished picture with nothing but its colour. SKIPS without the
kernel's Python."""
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

from _harness import check, report, section
from _tet_box import box, kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-fields-"))
os.environ["AI_CAD_FIELDS"] = str(TMP / "kept")
kernel_module("field_scale")
for name in ("mesh", "model", "opcache"):       # what `render` meshes solids with: nothing here has one
    sys.modules.setdefault(f"athena_kernel.{name}", types.ModuleType(name))
    setattr(sys.modules["athena_kernel"], name, sys.modules[f"athena_kernel.{name}"])
fg, fs, store, source, fd, graphs, foam = (kernel_module(n) for n in (
    "field_geometry", "field_scale", "field_store", "field_source", "field_draw", "graphs", "field_foam"))

SIZE = (900, 640)


def known(p):
    """A field that no mirrored, turned or swapped axis leaves the same."""
    return 20 + 1.0 * p[..., 0] + 4.0 * p[..., 1] + 9.0 * p[..., 2]


section("the scales")
for field in ("von_mises", "pressure"):
    s = fs.Scale(field, -4 if field == "pressure" else 0, 4)
    for v in (s.low, 0.31, 1.7, 3.3, s.high):
        got, far = s.read(np.round(s.paint(np.array([v]))[0] * 255))
        check(f"{field}: {v:g} reads back", abs(got - v) < 0.012 * (s.high - s.low) and far < 0.01, (got, far))
    lum = s.paint(np.linspace(s.low, s.high, 101)) @ [0.2126, 0.7152, 0.0722]
    half = lum if field == "von_mises" else lum[:51]
    check(f"{field}: it only grows lighter (to the middle), so it reads without colour",
          (np.diff(half) > -1e-9).all())
check("past an end is a colour of neither scale", min(fs.Scale(f, -1, 1).read(c * 255)[1] for f in (
    "von_mises", "pressure") for c in (fs.OVER, fs.UNDER)) > 0.2)
spiky = np.concatenate([np.linspace(0, 10, 5000), [80.0]])
s = fs.scale_for("von_mises", [spiky])
check("a lone spike does not take the scale, and what is cut off is said", s.high < 11 and "80" in fs.clipped(s, [spiky]),
      (s.high, fs.clipped(s, [spiky])))
s = fs.scale_for("pressure", [np.array([-3.0, 1.0])])
check("what has a sign has 0 in the middle", (s.low, s.high) == (-3.0, 3.0), (s.low, s.high))
s = fs.scale_for("von_mises", [np.array([1.0, 2.0]), np.array([7.0])])
check("one scale holds all that is compared", s.high == 7, s.high)

section("a solid: its skin and its cuts")
L, W, H = 30.0, 20.0, 10.0
mesh = box((L, W, H), (6, 4, 3), region=lambda c: 1 if c[0] < 15 else 2)
nodes = np.array(mesh.nodes)
save = {"nodes": nodes, "tets": mesh.tets, "tris": mesh.tris, "surfaces": None,
        "tet_body": [r - 1 for r in mesh.regions]}
facts = {"design": "t", "bodies": ["Left", "Right"], "keys": {}, "fields": ["temperature"], "mesh_mm": 5}
ID = store.save("heat", facts, {**save, "temps": known(nodes)})
check("a result is kept", ID and ID.startswith("heat-"), ID)
src = source.open_(ID)
for axis, at in ((0, 7.3), (1, 12.1), (2, 4.4), (0, 0.0), (2, H), (1, 5.0)):
    p = src.cut("temperature", axis, at)
    tri = p["points"][p["tris"]]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum() / 2
    whole = np.prod(np.delete([L, W, H], axis))
    check(f"cut at {'xyz'[axis]} = {at:g}: the whole section, each point its own value",
          abs(area / whole - 1) < 1e-6 and np.abs(p["values"]["v"] - known(p["points"])).max() < 1e-3,
          (area, whole))
p = src.surface("temperature")[0]
tri = p["points"][p["tris"]]
check("the skin has the values of its nodes", np.abs(p["values"]["v"] - known(p["points"])).max() < 1e-4)
p = src.surface("temperature", ["Right"])[0]
check("one body alone is that body", p["points"][p["tris"]][..., 0].min() == 15.0, p["points"][:, 0].min())
c = fd._clip(src.surface("temperature")[0], 2, 4.0, -1)
used = c["points"][np.unique(c["tris"])]
check("a skin cut open ends at the plane, its values with it",
      used[:, 2].max() < 4.0 + 1e-9 and np.abs(c["values"]["v"] - known(c["points"])).max() < 1e-3)


def drawn(**options):
    folder = Path(tempfile.mkdtemp(dir=TMP))
    got = fd.picture({"size": SIZE, "result": ID, **options}, str(folder))
    return got, Image.open(got["frames"][0]).convert("RGB")


def read(picture, scale, x, y):
    return scale.read(picture.getpixel((int(round(x)), int(round(y)))))


section("read off the finished picture: a cut, flat")
for axis, at in ((0, 11.0), (1, 6.0), (2, 7.0)):
    got, picture = drawn(section={"axis": "xyz"[axis], "at": at}, flat=True)
    scale = fs.Scale("temperature", *got["scale"])
    view = fd.View({"size": SIZE, "result": ID, "section": {"axis": "xyz"[axis], "at": at}, "flat": True}, [src])
    low, high = fd._window(view, src)
    size = fd.flat_size(SIZE, [(low, high)])
    x0, y0, _, _, each = fd.flat_frame((size[0] * 2, size[1] * 2), low, high)
    x0, y0, each = x0 / 2, y0 / 2 + int(fd._unit(size) * 0.058), each / 2
    b, c = (k for k in range(3) if k != axis)
    size = np.array([L, W, H])
    worst = 0
    for u, v in ((0.12, 0.15), (0.85, 0.2), (0.15, 0.8), (0.8, 0.88), (0.45, 0.55)):
        p = np.zeros(3)
        p[axis], p[b], p[c] = at, u * size[b], v * size[c]
        value, far = read(picture, scale, x0 + (p[b] - low[0]) * each, y0 + (high[1] - p[c]) * each)
        worst = max(worst, abs(value - known(p)))
    check(f"cut across {'xyz'[axis]}: five places give their own numbers, to 1 % of the scale",
          worst < 0.01 * (scale.high - scale.low), worst)

section("read off the finished picture: on the part, from every side")
SIDES = {"front": (1, 0), "back": (1, W), "left": (0, 0), "right": (0, L), "top": (2, H), "bottom": (2, 0)}
for name, (axis, at) in SIDES.items():
    got, picture = drawn(view=name)
    scale = fs.Scale("temperature", *got["scale"])
    view = fd.View({"size": SIZE, "result": ID, "view": name}, [src])
    patches = fd.parts(view, src)
    camera = fd.camera_for([p["points"][np.unique(p["tris"])] for p in patches], {"view": name}, SIZE)
    b, c = (k for k in range(3) if k != axis)
    size, worst = np.array([L, W, H]), 0
    for u, v in ((0.13, 0.12), (0.86, 0.17), (0.12, 0.81), (0.8, 0.86)):
        p = np.zeros(3)
        p[axis], p[b], p[c] = at, u * size[b], v * size[c]
        x, y, _ = camera.project(p[None])[0]
        value, far = read(picture, scale, x, y + int(SIZE[1] * 0.058))
        worst = max(worst, abs(value - known(p)))
    check(f"{name}: four places on that face give their own numbers, to 1.5 % of the scale",
          worst < 0.015 * (scale.high - scale.low), worst)
    # and the picture is the way round a person standing there sees it
    px = camera.project(np.array([[0, 0, 0], [L, 0, 0], [0, W, 0], [0, 0, H]], float))
    way = {"front": px[1, 0] > px[0, 0] and px[3, 1] < px[0, 1], "back": px[1, 0] < px[0, 0] and px[3, 1] < px[0, 1],
           "right": px[2, 0] > px[0, 0] and px[3, 1] < px[0, 1], "left": px[2, 0] < px[0, 0] and px[3, 1] < px[0, 1],
           "top": px[1, 0] > px[0, 0] and px[2, 1] < px[0, 1], "bottom": (px[1, 0] - px[0, 0]) * (px[2, 1] - px[0, 1]) > 0}
    check(f"{name}: right and up are where they are for somebody standing there", way[name], px[:, :2].tolist())

section("a pressed picture: stated range, several on one scale")
got, picture = drawn(range=[50, 100])
check("a stated range is used and what it cuts off is said", got["scale"] == [50, 100]
      and "is pink" in " ".join(got["says"]) and "is black" in " ".join(got["says"]), got["says"])
pixels = np.asarray(picture).reshape(-1, 3)
check("  ...and is seen: pink above, black below", (np.abs(pixels - fs.OVER * 255).max(axis=1) < 2).mean() > 0.01
      and (np.abs(pixels - fs.UNDER * 255).max(axis=1) < 2).mean() > 0.01)
other = store.save("heat", {**facts, "design": "u"}, {**save, "temps": known(nodes) + 100})
got, _ = drawn(result=[ID, other])
top = known(np.array([L, W, H]))
check("two results in one picture share one scale", abs(got["scale"][0] - 20) < 1e-3 and abs(got["scale"][1] - top - 100) < 1e-3,
      got["scale"])
for words, options in (("no field", {"field": "speed"}), ("not have", {"bodies": ["Nobody"]}), ("`range`", {"range": [3, 1]}),
                       ("no view", {"view": "sideways"}), ("nothing is at", {"section": {"axis": "x", "at": 99}}),
                       ("is kept", {"result": "heat-0000000000"}), ("is kept", {"result": "../../etc/passwd"})):
    try:
        drawn(**options)
        said = "it was drawn"
    except store.FieldError as exc:
        said = str(exc)
    check(f"what cannot be drawn is said: {options}", words in said, said)

section("time")
times = np.array([0.0, 1.0, 3.0])
frames = np.array([known(nodes) * k for k in (1.0, 2.0, 5.0)])
MARCH = store.save("heat", {**facts, "design": "m", "limits": [{"of": "x", "max": 9, "passed_at_s": 1.5}]},
                   {**save, "temps": frames[-1], "frame_t": times, "frames": frames})
m = source.open_(MARCH)
check("between two kept instants it is straight between them", np.abs(m.values("temperature", 2.0) - 3.5 * known(nodes)).max() < 1e-3)
check("  ...and the picture says so", "between the kept 1 and 3 s" in fd.title_at(times, 2.0) and
      "between" not in fd.title_at(times, 3.0), fd.title_at(times, 2.0))
folder = tempfile.mkdtemp(dir=TMP)
film = fd.video({"size": (640, 480), "result": MARCH, "seconds": 1}, folder, 12)
shown = [film["titles"][i] for i in film["moments"]]
check("a video shows the agent the start, the hottest, the passed limit and the end",
      shown[0].startswith("t = 0 s") and any("passes 9" in t for t in shown) and shown[-1].startswith("t = 3 s"), shown)
stamps = [float(film["titles"][i].split()[2]) for i in film["order"]]
check("its frames are evenly apart in time, first to last", len(stamps) == 12 and np.abs(
    np.array(stamps) - np.linspace(0, 3, 12)).max() < 0.13 and stamps == sorted(stamps), stamps)
scale = fs.Scale("temperature", *film["scale"])
# the middle of the top face is seen in the hero view: its number in each frame against the series
view = fd.View({"size": (640, 480), "result": MARCH}, [m])
inner = (int(640 / 1.13) // 2 * 2, int(480 / 1.21) // 2 * 2)
patches = fd.parts(view, m, 0.0)
camera = fd.camera_for([p["points"][np.unique(p["tris"])] for p in patches], {}, inner)
spot = np.array([L / 2, W / 2 + 1, H])
x, y, _ = camera.project(spot[None])[0]
off = []
for i in dict.fromkeys(film["order"]):
    frame = Image.open(film["frames"][i])
    t = float(film["titles"][i].split()[2])
    want = known(spot) * np.interp(t, times, [1, 2, 5])
    off.append(abs(read(frame, scale, x * 1.0, y + int(inner[1] * 0.058) + int(inner[1] * 0.032))[0] - want))
check("each frame has the number of its own instant, to 1.5 % of the scale",
      max(off) < 0.015 * (scale.high - scale.low), max(off))

section("box cells")
edges = [np.array([0, 1, 3, 6, 10.0]), np.array([0, 2, 5, 6.0]), np.array([0, 1, 2, 4, 5.0])]
mid = np.stack(np.meshgrid(*[(e[1:] + e[:-1]) / 2 for e in edges], indexing="ij"), axis=-1)
solid = np.full(mid.shape[:3], -1)
solid[1:3, 1, 1:3] = 0
for axis, at in ((0, 7.0), (1, 5.5), (2, 0.4)):
    p, k = fg.cut_boxes(edges, axis, at, {"v": known(mid)}, solid)
    where = p["points"].reshape(-1, 4, 3).mean(axis=1)
    where[:, axis] = (edges[axis][k] + edges[axis][k + 1]) / 2
    v = p["values"]["v"].reshape(-1, 4)[:, 0]
    ok = np.isfinite(v)
    check(f"a layer across {'xyz'[axis]}: each cell where it is, with its own value",
          np.abs(v[ok] - known(where[ok])).max() < 1e-9 and ok.sum() == (np.take(solid, k, axis) < 0).sum())
p = fg.skin_of_boxes(edges, solid, 0, {"v": known(mid)})
tri = p["points"][p["tris"]]
n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
volume = np.einsum("ij,ij->i", tri[:, 0], n).sum() / 6
want = 5.0 * 3.0 * 3.0
check("a body's skin of cells is closed and faces outward", abs(volume - want) < 1e-9 and np.abs(n.sum(axis=0)).max() < 1e-9,
      (volume, want))

section("cells of any shape")
# the same boxes as faces with owners, sheared, so that nothing is square
at = {}
pts, faces, own, nei = [], [], [], []


def corner(i, j, k):
    if (i, j, k) not in at:
        at[i, j, k] = len(pts)
        x, y, z = edges[0][i], edges[1][j], edges[2][k]
        pts.append((x + 0.3 * y, y + 0.2 * z, z))
    return at[i, j, k]


shape = solid.shape
number = np.arange(solid.size).reshape(shape)
inside, border = [], []
for a in range(3):
    b, c = (k for k in range(3) if k != a)
    for i in range(shape[a] + 1):
        for j in range(shape[b]):
            for k in range(shape[c]):
                ring = []
                for dj, dk in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    q = [0, 0, 0]
                    q[a], q[b], q[c] = i, j + dj, k + dk
                    ring.append(corner(*q))
                q = [0, 0, 0]
                q[a], q[b], q[c] = i, j, k
                if 0 < i < shape[a]:
                    r = list(q)
                    r[a] -= 1
                    inside.append((ring, number[tuple(r)], number[tuple(q)]))
                else:
                    q[a] = min(i, shape[a] - 1)
                    border.append((ring, number[tuple(q)]))
pts = np.array(pts)
labels = np.array([v for f in inside + border for v in f[0]])
starts = np.arange(0, len(labels) + 1, 4)
owner = np.array([f[1] for f in inside + border])
neighbour = np.array([f[2] for f in inside])
per_cell = np.arange(solid.size, dtype=float)
for axis, where in ((0, 5.1), (1, 3.3), (2, 2.7)):
    p = fg.cut_cells(pts, starts, labels, owner, neighbour, axis, where, {"v": per_cell})
    tri = p["points"][p["tris"]]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    middle = tri.mean(axis=1)
    y = middle[:, 1] - 0.2 * middle[:, 2]
    x = middle[:, 0] - 0.3 * y
    ijk = [np.clip(np.searchsorted(e, q, "right") - 1, 0, len(e) - 2) for e, q in zip(edges, (x, y, middle[:, 2]))]
    mine = p["values"]["v"][p["tris"][:, 0]]
    check(f"cut across {'xyz'[axis]}: every piece is of the cell it lies in", (mine == number[tuple(ijk)]).all(),
          (mine != number[tuple(ijk)]).sum())
    if axis == 2:
        check("  ...and together they are the whole section", abs(area.sum() - 60) < 1e-6, area.sum())

section("OpenFOAM's own files, both ways it writes them")
mesh_at = TMP / "polyMesh"
mesh_at.mkdir()
HEAD = 'FoamFile\n{{\n version 2.0;\n format {f};\n arch "LSB;label=32;scalar=64";\n class {c};\n}}\n// * * //\n\n'


def write(folder, way):
    bin_ = way == "binary"
    def put(name, cls, *lists):
        with open(folder / name, "wb") as fh:
            fh.write(HEAD.format(f=way, c=cls).encode())
            for a, kind, wide in lists:
                a = np.asarray(a)
                fh.write(f"\n{len(a) // wide}\n(".encode())
                if bin_:
                    fh.write(a.astype(kind).tobytes())
                elif wide == 3:
                    fh.write(b"\n" + b"\n".join(b"(%.9g %.9g %.9g)" % tuple(r) for r in a.reshape(-1, 3)) + b"\n")
                else:
                    fh.write(b"\n" + b"\n".join(b"%d" % v for v in a) + b"\n")
                fh.write(b")\n")
    put("points", "vectorField", (pts.ravel() / 1000, "<f8", 3))
    if bin_:
        put("faces", "faceCompactList", (starts, "<i4", 1), (labels, "<i4", 1))
    else:
        (folder / "faces").write_text(HEAD.format(f=way, c="faceList") + f"{len(starts) - 1}\n(\n" + "\n".join(
            f"4({' '.join(map(str, labels[a:a + 4]))})" for a in starts[:-1]) + "\n)\n")
    put("owner", "labelList", (owner, "<i4", 1))
    put("neighbour", "labelList", (neighbour, "<i4", 1))
    for name, a, wide, word in (("U", np.arange(3 * solid.size) / 7, 3, "Vector"), ("p", np.arange(solid.size) / 3, 1, "Scalar")):
        with open(folder / name, "wb") as fh:
            fh.write(HEAD.format(f=way, c=f"vol{word}Field").encode())
            fh.write(f"dimensions [0 1 -1 0 0 0 0];\n\ninternalField   nonuniform List<{word.lower()}> \n{solid.size}\n(".encode())
            fh.write(a.astype("<f8").tobytes() if bin_ else b"\n" + (b"\n".join(
                b"(%.12g %.12g %.12g)" % tuple(r) for r in a.reshape(-1, 3)) if wide == 3 else b"\n".join(
                b"%.12g" % v for v in a)) + b"\n")
            fh.write(b")\n;\n\nboundaryField\n{\n}\n")


for way in ("binary", "ascii"):
    write(mesh_at, way)
    got = foam.read_mesh(mesh_at)
    check(f"{way}: the mesh", np.allclose(got["points"], pts, atol=1e-5) and (got["starts"] == starts).all()
          and (got["labels"] == labels).all() and (got["owner"] == owner).all() and (got["neighbour"] == neighbour).all())
    check(f"{way}: its fields", np.allclose(foam.read_cells(mesh_at / "U", solid.size).ravel(), np.arange(3 * solid.size) / 7)
          and np.allclose(foam.read_cells(mesh_at / "p", solid.size), np.arange(solid.size) / 3))
(mesh_at / "k").write_text(HEAD.format(f="ascii", c="volScalarField") + "internalField   uniform 2.5e-3;\n")
check("a field that is one number", (foam.read_cells(mesh_at / "k", 4) == 0.0025).all())

section("streamlines")
n = 24
line = np.linspace(-10, 10, n + 1)
c = (line[1:] + line[:-1]) / 2
x, y, z = np.meshgrid(c, c, c[:4], indexing="ij")
turning = np.stack([-y, x, 0 * z], axis=-1)
flow = fg.BoxFlow([line, line, line[:5]], turning, np.full(x.shape, -1))
(path, speed), = fg.streamlines(flow, [[5.0, 0.0, -8.5]], 0.25, most=200)
r = np.hypot(path[:, 0], path[:, 1])
check("in air that turns, a path is a circle, and its speed the radius", np.abs(r - 5).max() < 0.05
      and np.abs(speed - 5).max() < 0.05, (r.min(), r.max()))
check("  ...and it goes the way the air does", np.cross(path[len(path) // 2, :2], path[len(path) // 2 + 1, :2]) > 0)
near = fg.CellFlow(np.stack([x, y, z], -1).reshape(-1, 3), turning.reshape(-1, 3), np.full(x.size, 1.2),
                   np.array([-10, -10, -10.0]), np.array([10, 10, line[4]]))
v, ok = near(np.array([[4.0, 1.0, -8.5], [40.0, 0, 0]]))
check("among cells of any shape too, and nowhere outside", np.abs(v[0] - [-1, 4, 0]).max() < 0.15 and ok.tolist() == [True, False], v.tolist())

section("graphs")
t = np.linspace(0, 10, 400)
rows = store.save("coupled", {"names": ["joint.arm", "heat.Board.max", "wild"], "units": ["deg", "°C", ""],
                              "limits": [{"of": "heat.Board.max", "max": 60, "ok": False, "passed_at_s": 5.0, "at_s": 10}],
                              "fields": ["motion"], "status": "CUT SHORT", "doubts": ["THE STEP IS TOO COARSE"]},
                  {"t": t, "series": np.array([30 * np.sin(t), 20 + 8 * t, t ** 2])})
lines, limits, events, said = graphs.of_result(rows)
check("a coupled run's names, units and doubts come out of it", [k.name for k in lines] == ["joint.arm", "heat.Board.max", "wild"]
      and any("CUT SHORT" in w for w in said) and any("COARSE" in w for w in said), said)
told, size = graphs.draw(lines, TMP / "graph.png", limits=limits, said=said)
check("what is told of a line is what it did", told[1].startswith("heat.Board.max: 20 to 100 °C") and "most 100 at t = 10" in told[1], told[1])
# the line's own colour, column by column, against the series
picture = np.asarray(Image.open(TMP / "graph.png").convert("RGB")).astype(int)
one = [k for k in lines if k.name == "wild"]
graphs.draw(one, TMP / "one.png", size=(1500, 700))
picture = np.asarray(Image.open(TMP / "one.png").convert("RGB")).astype(int)
hit = np.abs(picture - graphs.LINES[0][0]).max(axis=2) < 40
frame = np.argwhere((picture == (150, 155, 163)).all(axis=2))
(y0, x0), (y1, x1) = frame.min(axis=0), frame.max(axis=0)
off = []
for share in (0.1, 0.35, 0.6, 0.9):
    column = int(x0 + share * (x1 - x0))
    at_y = np.flatnonzero(hit[y0 + 2:y1 - 2, column]).mean() + y0 + 2
    pad = 0.06 * 100
    off.append(abs((y1 - at_y) / (y1 - y0) * (100 + 2 * pad) - pad - (share * 10) ** 2))
check("a line stands where its numbers are", max(off) < 1.0, off)
check("names are found whole or by their beginning, and a wrong one is answered with those there are",
      [k.name for k in graphs.choose(lines, ["heat.Board"])] == ["heat.Board.max"])
try:
    graphs.choose(lines, ["nope"])
    said = ""
except store.FieldError as exc:
    said = str(exc)
check("  ...", "joint.arm" in said, said)
logged, over = graphs.of_log([["a", 1], ["a", 3], ["b", {"t": 0.5, "u": 2, "v": 3}], ["b", {"t": 1.0, "u": 4, "v": 5}],
                              ["c", [0, 1]], ["c", [2, 9]], ["words", "x"], ["lone", 5]])
check("a script's log is read as it was logged", {k.name: (k.t.tolist(), k.y.tolist()) for k in logged} == {
    "a": ([0, 1], [1, 3]), "b.u": ([0.5, 1], [2, 4]), "b.v": ([0.5, 1], [3, 5]), "c": ([0, 2], [1, 9])},
      {k.name: (k.t.tolist(), k.y.tolist()) for k in logged})

section("what is kept, and for how long")
again = store.save("heat", facts, {**save, "temps": known(nodes)})
check("the same answer twice is one file", again == ID)
with store.answering() as say:
    id_ = store.save("heat", {**facts, "design": "v"}, {**save, "temps": known(nodes)})
    answer = say({"measured": True, "x": 1})
check("an answer names what can be drawn of it, first", list(answer)[0] == "drawable" and answer["drawable"]["result"] == id_
      and answer["drawable"]["mb"] > 0, answer)
with store.answering() as say:
    store.save("heat", {**facts, "design": "w"}, {**save, "temps": known(nodes)})
    check("one that was not measured names nothing", "drawable" not in say({"measured": False}))
old = store.folder() / f"{other}.npz"
os.utime(old, (time.time() - 5000, time.time() - 5000))
store.prune(keep=sum(r[2] for r in store.rows()) - 10)
check("past the limit the longest unused goes, and only it", not old.exists() and (store.folder() / f"{ID}.npz").exists())
os.environ["AI_CAD_FIELDS"] = "off"
check("turned off, nothing is kept and nothing fails", store.save("heat", facts, {"nodes": nodes}) is None)
os.environ["AI_CAD_FIELDS"] = str(TMP / "kept")
check("facts are plain JSON", json.loads(json.dumps(src.facts)) == src.facts)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=80))
