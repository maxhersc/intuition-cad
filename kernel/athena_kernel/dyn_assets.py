"""THINGS A WORLD IS FURNISHED WITH (`w.add`, docs/sim/world.md), read from files as they come: glTF
(`.glb`, `.gltf`), OBJ (with its `.mtl`), STL, PLY, each to

    [{"v": [n, 3], "f": [m, 3], "uv": [n, 2] or None, "picture": uint8 [h, w, 3] or None, "colour": [r, g, b, a]}]

one for each material, in the file's own unit and axes, `uv` measured from the picture's top left. MuJoCo
reads its own scene files and URDF itself (`World.add`). numpy only; Pillow for pictures.

Not read, and said: a glTF's animations, its skins (it stands as it was drawn), Draco and meshopt
compression."""
import base64
import io
import json
import os
import struct
from urllib.parse import unquote

KINDS = (".glb", ".gltf", ".obj", ".stl", ".ply")
WHITE = [0.8, 0.8, 0.8, 1.0]


def read(np, path, said=lambda words: None):
    """The pieces of a file, as above. Raises ValueError."""
    kind = os.path.splitext(path)[1].lower()
    if kind not in KINDS:
        raise ValueError(f"{os.path.basename(path)}: a shape is read from {', '.join(KINDS)}, and a MuJoCo or "
                         f"URDF scene from .xml, .mjcf or .urdf")
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        out = {".glb": _gltf, ".gltf": _gltf, ".obj": _obj, ".stl": _stl, ".ply": _ply}[kind](np, raw, path, said)
    except (KeyError, IndexError, struct.error, UnicodeDecodeError) as exc:
        raise ValueError(f"{os.path.basename(path)} could not be read as {kind} ({type(exc).__name__}: {exc})") from None
    out = [p for p in out if len(p["f"])]
    if not out:
        raise ValueError(f"{os.path.basename(path)} has no triangles in it")
    return out


def piece(np, v, f, uv=None, picture=None, colour=None):
    return {"v": np.asarray(v, dtype=float).reshape(-1, 3), "f": np.asarray(f, dtype=np.int64).reshape(-1, 3),
            "uv": None if uv is None else np.asarray(uv, dtype=float).reshape(-1, 2), "picture": picture,
            "colour": list(WHITE if colour is None else colour)}


def picture(np, raw):
    from PIL import Image
    return np.array(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.uint8)


# ── glTF ────────────────────────────────────────────────────────────────────

_TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _gltf(np, raw, path, said):
    here, first = os.path.dirname(path), None
    if raw[:4] == b"glTF":
        at, doc = 12, None
        while at < len(raw):
            size, kind = struct.unpack_from("<II", raw, at)
            data = raw[at + 8:at + 8 + size]
            if kind == 0x4E4F534A:
                doc = json.loads(data)
            elif kind == 0x004E4942 and first is None:
                first = data
            at += 8 + size
    else:
        doc = json.loads(raw.decode("utf-8"))
    need = set(doc.get("extensionsRequired") or []) - {"KHR_texture_transform", "KHR_materials_unlit",
                                                       "KHR_mesh_quantization"}
    if need:
        raise ValueError(f"{os.path.basename(path)} needs {', '.join(sorted(need))}, which is not read here")

    def uri(x):
        if x.startswith("data:"):
            return base64.b64decode(x.split(",", 1)[1])
        with open(os.path.join(here, unquote(x)), "rb") as fh:
            return fh.read()
    buffers = [first if "uri" not in b else uri(b["uri"]) for b in doc.get("buffers", [])]

    def view(i):
        v = doc["bufferViews"][i]
        return buffers[v["buffer"]][v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]], v.get("byteStride")

    def accessor(i, whole=False):
        a = doc["accessors"][i]
        kind, wide = np.dtype(_TYPES[a["componentType"]]), _WIDE[a["type"]]
        out = np.zeros((a["count"], wide), dtype=kind)
        if "bufferView" in a:
            data, stride = view(a["bufferView"])
            stride = stride or kind.itemsize * wide
            out = np.ndarray((a["count"], wide), kind, data, a.get("byteOffset", 0), (stride, kind.itemsize)).copy()
        if "sparse" in a:
            s = a["sparse"]
            at = np.frombuffer(view(s["indices"]["bufferView"])[0], _TYPES[s["indices"]["componentType"]], s["count"],
                               s["indices"].get("byteOffset", 0))
            out[at] = np.frombuffer(view(s["values"]["bufferView"])[0], kind, s["count"] * wide,
                                    s["values"].get("byteOffset", 0)).reshape(-1, wide)
        if whole:
            return out.reshape(-1)
        if a.get("normalized") and kind.kind in "iu":
            return np.maximum(out / float(np.iinfo(kind).max), -1.0)
        return out.astype(float)

    pictures = {}

    def image(tex):
        i = doc["textures"][tex].get("source")
        if i is None:
            said("a picture in a form that is not read (KTX2, WebP by extension) was left out")
            return None
        if i not in pictures:
            im = doc["images"][i]
            pictures[i] = picture(np, view(im["bufferView"])[0] if "bufferView" in im else uri(im["uri"]))
        return pictures[i]

    def look(i):
        if i is None:
            return None, WHITE, 0
        m = doc["materials"][i]
        p = m.get("pbrMetallicRoughness") or {}
        colour = list(p.get("baseColorFactor") or [1, 1, 1, 1])
        if m.get("alphaMode", "OPAQUE") != "BLEND":
            colour[3] = 1.0
        colour[:3] = [12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in colour[:3]]
        t = p.get("baseColorTexture")
        return (image(t["index"]) if t else None), colour, (t or {}).get("texCoord", 0)

    def local(n):
        if "matrix" in n:
            return np.array(n["matrix"], dtype=float).reshape(4, 4).T
        x, y, z, w = n.get("rotation") or (0, 0, 0, 1)
        turn = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        out = np.eye(4)
        out[:3, :3] = turn * np.array(n.get("scale") or (1, 1, 1), dtype=float)
        out[:3, 3] = n.get("translation") or (0, 0, 0)
        return out

    out = []

    def walk(i, above):
        n = doc["nodes"][i]
        m = above @ local(n)
        for p in doc["meshes"][n["mesh"]]["primitives"] if "mesh" in n else ():
            mode = p.get("mode", 4)
            if mode not in (4, 5, 6) or "POSITION" not in p["attributes"]:
                continue                        # points and lines
            v = accessor(p["attributes"]["POSITION"])
            f = accessor(p["indices"], True).astype(np.int64) if "indices" in p else np.arange(len(v))
            if mode == 4:
                f = f[:len(f) // 3 * 3].reshape(-1, 3)
            elif mode == 5:
                f = np.column_stack([f[:-2], f[1:-1], f[2:]])
                f[1::2] = f[1::2, [1, 0, 2]]
            else:
                f = np.column_stack([np.full(len(f) - 2, f[0]), f[1:-1], f[2:]])
            pic, colour, which = look(p.get("material"))
            uv = p["attributes"].get(f"TEXCOORD_{which}")
            if np.linalg.det(m[:3, :3]) < 0:
                f = f[:, ::-1]
            out.append(piece(np, v @ m[:3, :3].T + m[:3, 3], f, None if uv is None or pic is None else accessor(uv),
                             pic if uv is not None else None, colour))
        for c in n.get("children", ()):
            walk(c, m)
    scenes = doc.get("scenes")
    roots = (scenes[doc.get("scene", 0)].get("nodes", []) if scenes else
             sorted(set(range(len(doc.get("nodes", [])))) - {c for n in doc.get("nodes", []) for c in n.get("children", ())}))
    for i in roots:
        walk(i, np.eye(4))
    if doc.get("skins") or doc.get("animations"):
        said(f"{os.path.basename(path)} has a skeleton or an animation, which is not played: it stands as it was drawn")
    return out


# ── the plain ones ──────────────────────────────────────────────────────────

def _materials(np, path, said):
    got, now = {}, None
    if not os.path.exists(path):
        said(f"{os.path.basename(path)} is not there, so its colours are not")
        return got
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            w = line.split()
            if not w:
                continue
            if w[0] == "newmtl":
                now = got[" ".join(w[1:])] = {"colour": list(WHITE), "picture": None}
            elif now is None:
                continue
            elif w[0] == "Kd":
                now["colour"][:3] = [float(x) for x in w[1:4]]
            elif w[0] == "d":
                now["colour"][3] = float(w[-1])
            elif w[0] == "map_Kd":
                at = os.path.join(os.path.dirname(path), line.split(None, 1)[1].strip().replace("\\", "/"))
                if os.path.exists(at):
                    with open(at, "rb") as pic:
                        now["picture"], now["colour"][:3] = picture(np, pic.read()), [1.0, 1.0, 1.0]
                else:
                    said(f"the picture {os.path.basename(at)} of {os.path.basename(path)} is not there")
    return got


def _obj(np, raw, path, said):
    v, t, looks, now, by = [], [], {}, None, {}
    for line in raw.decode("utf-8", errors="replace").replace("\\\n", " ").splitlines():
        w = line.split()
        if not w:
            continue
        if w[0] == "v":
            v.append([float(x) for x in w[1:4]])
        elif w[0] == "vt":
            t.append([float(w[1]), 1 - float(w[2]) if len(w) > 2 else 0.0])
        elif w[0] == "mtllib":
            looks.update(_materials(np, os.path.join(os.path.dirname(path), line.split(None, 1)[1].strip()), said))
        elif w[0] == "usemtl":
            now = " ".join(w[1:])
        elif w[0] == "f":
            corners = []
            for c in w[1:]:
                i = (c.split("/") + ["", ""])[:2]
                a, b = int(i[0]), int(i[1]) if i[1] else 0
                corners.append((a - 1 if a > 0 else len(v) + a, b - 1 if b > 0 else len(t) + b if b else -1))
            by.setdefault(now, []).extend([corners[0], corners[k], corners[k + 1]] for k in range(1, len(corners) - 1))
    out = []
    v, t = np.array(v, dtype=float).reshape(-1, 3), np.array(t, dtype=float).reshape(-1, 2)
    for name, faces in by.items():
        c = np.array(faces, dtype=np.int64).reshape(-1, 2)
        pairs, at = np.unique(c, axis=0, return_inverse=True)
        look = looks.get(name) or {"colour": None, "picture": None}
        worn = look["picture"] is not None and (pairs[:, 1] >= 0).all()
        out.append(piece(np, v[pairs[:, 0]], at.reshape(-1, 3), t[pairs[:, 1]] if worn else None,
                         look["picture"] if worn else None, look["colour"]))
    return out


def _stl(np, raw, path, said):
    n = struct.unpack_from("<I", raw, 80)[0] if len(raw) >= 84 else -1
    if len(raw) == 84 + 50 * n:
        rows = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
        t = rows["v"].astype(float).reshape(-1, 3)
    else:
        words = raw.decode("ascii", errors="replace").split()
        t = np.array([[float(x) for x in words[i + 1:i + 4]] for i, w in enumerate(words) if w == "vertex"])
    v, f = np.unique(np.asarray(t).reshape(-1, 3), axis=0, return_inverse=True)
    return [piece(np, v, f.reshape(-1, 3))]


def _ply(np, raw, path, said):
    head, body = raw.split(b"end_header", 1)
    body = body[body.index(b"\n") + 1:]
    lines = head.decode("ascii").split("\n")
    form = next(w.split()[1] for w in lines if w.startswith("format"))
    names = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2",
             "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4",
             "double": "f8", "float64": "f8"}
    parts = []
    for line in lines:
        w = line.split()
        if w[:1] == ["element"]:
            parts.append([w[1], int(w[2]), []])
        elif w[:1] == ["property"]:
            parts[-1][2].append(w[1:])
    end, at, text = "<" if "little" in form else ">", 0, body.split() if form == "ascii" else None
    v, tint, faces = None, None, []
    for name, count, fields in parts:
        if not any(f[0] == "list" for f in fields):
            if text is not None:
                n = len(fields)
                rows = np.array(text[at:at + n * count], dtype=float).reshape(count, n)
                at, got = at + n * count, {f[1]: rows[:, i] for i, f in enumerate(fields)}
            else:
                kind = np.dtype([(f[1], end + names[f[0]]) for f in fields])
                rows = np.frombuffer(body, kind, count, at)
                at, got = at + kind.itemsize * count, {f[1]: rows[f[1]].astype(float) for f in fields}
            if name == "vertex":
                v = np.column_stack([got["x"], got["y"], got["z"]])
                if "red" in got:
                    tint = np.column_stack([got["red"], got["green"], got["blue"]]).mean(axis=0) / 255.0
            continue
        for _ in range(count):
            for f in fields:
                if text is not None:
                    n = int(text[at]) if f[0] == "list" else 1
                    row = [float(x) for x in text[at + (f[0] == "list"):at + (f[0] == "list") + n]]
                    at += n + (f[0] == "list")
                elif f[0] == "list":
                    c = np.dtype(end + names[f[1]])
                    n = int(np.frombuffer(body, c, 1, at)[0])
                    k = np.dtype(end + names[f[2]])
                    row = np.frombuffer(body, k, n, at + c.itemsize).tolist()
                    at += c.itemsize + k.itemsize * n
                else:
                    at += np.dtype(names[f[0]]).itemsize
                    continue
                if name == "face" and f[-1] in ("vertex_indices", "vertex_index"):
                    faces += [[row[0], row[i], row[i + 1]] for i in range(1, len(row) - 1)]
    if tint is not None:
        said(f"{os.path.basename(path)} is coloured point by point: the whole is given their mean colour")
    return [piece(np, v, np.array(faces, dtype=np.int64), None, None, None if tint is None else [*tint.tolist(), 1.0])]


# ── what it collides as ─────────────────────────────────────────────────────

def lumps(np, v, f):
    """The shape's separate pieces: [(v, f)], so that the walls and the table of a room each collide as
    themselves. Triangles are of one piece across an edge that is those two's alone, so that two boxes
    which stand against each other, and share a corner or an edge, are still two."""
    points, at = np.unique(np.round(v, 7), axis=0, return_inverse=True)
    f = at.reshape(-1)[f]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    if not len(f):
        return []
    edges = np.sort(f[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    _, which, count = np.unique(edges, axis=0, return_inverse=True, return_counts=True)
    which = which.reshape(-1)
    rows = np.argsort(which, kind="stable")
    rows = rows[count[which[rows]] == 2].reshape(-1, 2) // 3           # the two triangles of each such edge
    label = np.arange(len(f))
    while True:                                 # each triangle takes the least name among its neighbours'
        least = label[rows].min(axis=1)
        new = label.copy()
        for c in range(2):
            np.minimum.at(new, rows[:, c], least)
        new = new[new]
        if (new == label).all():
            break
        label = new
    out = []
    for name in np.unique(label):
        mine = f[label == name]
        used, again = np.unique(mine, return_inverse=True)
        out.append((points[used], again.reshape(-1, 3)))
    return out


def volume(np, v, f):
    t = v[f] - v.mean(axis=0)
    return abs(float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()) / 6)
