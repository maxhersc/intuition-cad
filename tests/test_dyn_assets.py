"""Shapes made elsewhere, read into a world (`kernel/athena_kernel/dyn_assets.py`): every format written here
by hand, byte by byte, with a known answer. No kernel. SKIPS without numpy or Pillow."""
import io
import importlib.util
import json
import struct
import sys
import tempfile
from pathlib import Path

from _harness import check, report, section

try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    print(f"SKIP  {exc}")
    raise SystemExit(0)

_spec = importlib.util.spec_from_file_location("athena_dyn_assets", Path(__file__).resolve().parents[1] / "kernel/athena_kernel/dyn_assets.py")
dyn_assets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dyn_assets)

TMP = Path(tempfile.mkdtemp(prefix="athena-assets-"))
# a tetrahedron with legs of 1, 2 and 3
V = np.array([[0, 0, 0], [1, 0, 0], [0, 2, 0], [0, 0, 3]], float)
F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])


def read(name, raw):
    (TMP / name).write_bytes(raw)
    said = []
    return dyn_assets.read(np, str(TMP / name), said), said


def volume(p):
    t = np.asarray(p["v"])[np.asarray(p["f"])]
    return float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)


section("glTF: a tree of turned and scaled nodes, a colour, a picture")
png = io.BytesIO()
Image.fromarray(np.array([[[255, 0, 0], [0, 255, 0]]], np.uint8)).save(png, "PNG")
blobs = [V.astype("<f4").tobytes(), F.astype("<u2").tobytes(), np.zeros((4, 2), "<f4").tobytes(), png.getvalue()]
blobs = [b + b"\0" * (-len(b) % 4) for b in blobs]
starts = [sum(map(len, blobs[:i])) for i in range(len(blobs))]
doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
       "nodes": [{"scale": [2, 2, 2], "translation": [5, 0, 0], "children": [1, 2]},
                 {"mesh": 0, "rotation": [0, 0, 2 ** -0.5, 2 ** -0.5]}, {"mesh": 1}],
       "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]},
                  {"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 2}, "indices": 1, "material": 1}]}],
       "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.4, 0.6, 1]}},
                     {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
       "textures": [{"source": 0}], "images": [{"bufferView": 3, "mimeType": "image/png"}],
       "buffers": [{"byteLength": sum(map(len, blobs))}],
       "bufferViews": [{"buffer": 0, "byteOffset": s, "byteLength": len(b)} for s, b in zip(starts, blobs)],
       "accessors": [{"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3"},
                     {"bufferView": 1, "componentType": 5123, "count": 12, "type": "SCALAR"},
                     {"bufferView": 2, "componentType": 5126, "count": 4, "type": "VEC2"}]}
js = json.dumps(doc).encode()
js += b" " * (-len(js) % 4)
body = b"".join(blobs)
raw = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(body), 0x004E4942) + body
got, said = read("a.glb", b"glTF" + struct.pack("<II", 2, 12 + len(raw)) + raw)
check("two pieces", len(got) == 2, len(got))
check("each of the volume its scale gives it", all(abs(volume(p) - 8) < 1e-5 for p in got), [volume(p) for p in got])
ends = np.asarray(got[0]["v"])
check("turned about Z, then scaled, then moved", any(np.allclose(p, [5, 2, 0], atol=1e-5) for p in ends)
      and any(np.allclose(p, [1, 0, 0], atol=1e-5) for p in ends), ends.tolist())
check("its colour", got[0]["picture"] is None and got[0]["colour"][0] < got[0]["colour"][2] < 1, got[0]["colour"])
check("its picture, out of the file", got[1]["picture"] is not None and got[1]["picture"].shape == (1, 2, 3)
      and got[1]["uv"].shape == (4, 2), None)

section("Its pieces")


def box(low, high):
    v = np.array([[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])], float)
    return v, np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                        [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


a, b = box((0, 0, 0), (1, 1, 1)), box((1, 0, 0), (2, 1, 3))     # against each other, two edges the same
got = dyn_assets.lumps(np, np.concatenate([a[0], b[0]]), np.concatenate([a[1], b[1] + 8]))
check("two boxes side by side are two, though they share corners", sorted(round(dyn_assets.volume(np, *p), 6) for p in got)
      == [1, 3], len(got))

section("OBJ, STL, PLY")
obj = "mtllib a.mtl\n" + "".join("v %g %g %g\n" % tuple(v) for v in V) + "usemtl red\n" \
    + "".join("f %d %d %d\n" % tuple(f + 1) for f in F[:2]) + "usemtl none\nf -4//1 -1//1 -2//1\nf 2 3 4\n"
(TMP / "a.mtl").write_text("newmtl red\nKd 1 0 0\n")
got, said = read("a.obj", obj.encode())
check("an OBJ, a piece for each material, its indices counted from either end",
      abs(sum(volume(p) for p in got) - 1) < 1e-9 and list(got[0]["colour"][:3]) == [1, 0, 0], [p["colour"] for p in got])
t = V[F].astype("<f4")
rows = np.zeros(4, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
rows["v"] = t
got, _ = read("b.stl", b"solid but binary".ljust(80) + struct.pack("<I", 4) + rows.tobytes())
check("a binary STL, though it starts with the word for the other kind", abs(volume(got[0]) - 1) < 1e-6, volume(got[0]))
text = "solid a\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join("vertex %g %g %g\n" % tuple(p) for p in f)
                             + "endloop\nendfacet\n" for f in V[F]) + "endsolid a\n"
got, _ = read("c.stl", text.encode())
check("an STL in text", abs(volume(got[0]) - 1) < 1e-6, volume(got[0]))
head = "ply\nformat {} 1.0\nelement vertex 4\nproperty float x\nproperty float y\nproperty float z\n" \
       "element face 4\nproperty list uchar int vertex_indices\nend_header\n"
got, _ = read("d.ply", (head.format("ascii") + "".join("%g %g %g\n" % tuple(v) for v in V)
                        + "".join("3 %d %d %d\n" % tuple(f) for f in F)).encode())
check("a PLY in text", abs(volume(got[0]) - 1) < 1e-6, volume(got[0]))
got, _ = read("e.ply", head.format("binary_little_endian").encode() + V.astype("<f4").tobytes()
              + b"".join(struct.pack("<B3i", 3, *map(int, f)) for f in F))
check("a PLY in binary", abs(volume(got[0]) - 1) < 1e-6, volume(got[0]))
exc = None
try:
    read("f.step", b"ISO-10303-21;")
except Exception as got:  # noqa: BLE001
    exc = got
check("what it does not read is said", exc and "step" in str(exc), exc)

raise SystemExit(report(min_checks=12))
