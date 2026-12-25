"""A finished `flow(engine="fitted")` run read as a solved field: OpenFOAM's own files, as
the run left them, so no engine is needed and nothing is solved. numpy only.

The skin (pressure and friction, face by face) is in the run's `postProcessing` and stays;
the cells are the flow itself, which goes when newer runs pass `AI_CAD_AIRFLOW_KEEP_GB`
(`cfd_engine.prune`), and then only the skin can be drawn."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from . import cfd_engine, field_geometry as fg
from .field_store import FieldError

SKIN = ["pressure", "friction"]
CELLS = ["speed", "velocity_x", "velocity_y", "velocity_z", "pressure"]
_COUNT = re.compile(rb"(?:^|\n|>)\s*(\d+)\s*\(")


def _file(path):
    raw = path.read_bytes()
    head = raw[:raw.index(b"}") + 1]
    return raw, b"binary" in head, 8 if b"label=64" in head else 4, 4 if b"scalar=32" in head else 8


def _list(raw, start, binary, kind, width, wide=1):
    """(the numbers of the list that begins after *start*, where it ends)."""
    got = _COUNT.search(raw, start)
    if got is None:
        return np.zeros(0), start
    n, at = int(got.group(1)) * wide, got.end()
    if binary:
        end = at + n * width
        return np.frombuffer(raw, dtype=f"<{kind}{width}", count=n, offset=at), end
    end = raw.index(b"\n)", at)
    words = raw[at:end].replace(b"(", b" ").replace(b")", b" ")
    return np.array(words.split(), dtype=float if kind == "f" else np.int64), end


def _body(raw):
    """Where a file's data begins: after its header."""
    return raw.index(b"}") + 1


def read_mesh(folder):
    """{points mm, starts, labels, owner, neighbour} of one `polyMesh`."""
    raw, binary, _, real = _file(folder / "points")
    points = _list(raw, _body(raw), binary, "f", real, 3)[0].reshape(-1, 3) * 1000.0
    raw, binary, label, _ = _file(folder / "faces")
    if b"faceCompactList" in raw[:raw.index(b"}")]:
        starts, end = _list(raw, _body(raw), binary, "i", label)
        labels, _ = _list(raw, end, binary, "i", label)
    else:                                   # one line a face: n(a b c d)
        rows = re.findall(rb"(\d+)\(([\d ]+)\)", raw[_body(raw):])
        starts = np.concatenate([[0], np.cumsum([int(n) for n, _ in rows])])
        labels = np.array(b" ".join(r for _, r in rows).split(), dtype=np.int64)
    out = {"points": points, "starts": starts.astype(np.int64), "labels": labels.astype(np.int64)}
    for name in ("owner", "neighbour"):
        raw, binary, label, _ = _file(folder / name)
        out[name] = _list(raw, _body(raw), binary, "i", label)[0].astype(np.int64)
    return out


def read_cells(path, cells):
    """A volume field's value in each cell: (n,) or (n, 3)."""
    raw, binary, _, real = _file(path)
    at = raw.index(b"internalField")
    line = raw[at:raw.index(b"\n", at)]
    wide = 3 if b"vol" in raw[:_body(raw)] and b"Vector" in raw[:_body(raw)] else 1
    if b"nonuniform" not in line:
        value = np.array(re.findall(rb"[-+.\deE]+", line.split(b"uniform", 1)[1].split(b";")[0]), dtype=float)
        return np.tile(value, (cells, 1)) if wide == 3 else np.full(cells, value[0])
    got = _list(raw, at, binary, "f", real, wide)[0].astype(float)
    return got.reshape(-1, 3) if wide == 3 else got


class Case:
    """One finished run: what it is of, its skins, and cuts of its cells."""

    def __init__(self, job):
        self.where = cfd_engine.folder(job)
        self.plan = cfd_engine._read(self.where / "plan.json")
        said = cfd_engine._read(self.where / "status.json") or {}
        self.result = cfd_engine._read(self.where / "result.json")
        if self.plan is None:
            raise FieldError(f"there is no airflow run {job!r} here")
        if self.result is None or said.get("state") not in ("done", "out of time"):
            raise FieldError(f"airflow run {job} is {said.get('state', 'not finished')}: it is drawn once it is "
                             f"done. `simulate` `flow` with job={job!r} says how it stands")
        self.case = self.where / self.plan["meshes"][-1]["folder"]
        self.density = self.plan["density"]
        self.names = self.plan["facts"]["names"]             # {b0: the body's name}
        self._meshes = None

    @property
    def settled(self):
        return bool(self.result["meshes"][-1]["settled"])

    def skin(self, key):
        """One body's skin, face by face: pressure and friction, Pa."""
        found = sorted((self.case / "postProcessing" / f"skin_{key}").glob("*/*.vtk"),
                       key=lambda p: float(p.parent.name))
        if not found:
            return None
        points, faces, fields = read_surface(found[-1])
        if not len(faces):
            return None
        values = {}
        if "p" in fields:
            values["pressure"] = fields["p"] * self.density
        if "wallShearStress" in fields:
            values["friction"] = np.linalg.norm(fields["wallShearStress"], axis=1) * self.density
        got = fg.polygons(points * 1000.0, faces, values)
        got["body"] = self.names[key]
        return got

    def places(self):
        places = sorted(self.case.glob("processor*")) or [self.case]
        out = []
        for place in places:
            times = [p for p in place.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name)
                     and (p / "U").is_file() and float(p.name) > 0]
            if not times or not (place / "constant" / "polyMesh" / "points").is_file():
                raise FieldError(f"the cells of airflow run {self.where.name} are gone (runs are kept up to "
                                 f"{cfd_engine.KEEP_BYTES / 1e9:g} GB), so only its bodies' skins can be drawn: "
                                 f"`field` \"pressure\" or \"friction\" with no `section`. Running it again brings "
                                 f"them back")
            out.append((place / "constant" / "polyMesh", max(times, key=lambda p: float(p.name))))
        return out

    def meshes(self):
        """[(mesh, {field: per cell})], one a process of the run."""
        if self._meshes is None:
            self._meshes = []
            for mesh_at, time_at in self.places():
                m = read_mesh(mesh_at)
                cells = int(m["owner"].max()) + 1
                u = read_cells(time_at / "U", cells)
                self._meshes.append((m, {
                    "speed": np.linalg.norm(u, axis=1), "pressure": read_cells(time_at / "p", cells) * self.density,
                    **{f"velocity_{'xyz'[a]}": u[:, a] for a in range(3)}}))
        return self._meshes

    def cut(self, axis, at):
        return fg.joined([fg.cut_cells(m["points"], m["starts"], m["labels"], m["owner"], m["neighbour"], axis, at, v)
                          for m, v in self.meshes()])

    def flow(self):
        """The velocity anywhere, for streamlines."""
        middles, speed, size = [], [], []
        for m, v in self.meshes():
            count = np.diff(m["starts"])
            face = np.add.reduceat(m["points"][m["labels"]], m["starts"][:-1], axis=0) / count[:, None]
            cells = len(v["speed"])
            total, n = np.zeros((cells, 3)), np.zeros(cells)
            low, high = np.full((cells, 3), np.inf), np.full((cells, 3), -np.inf)
            for of, faces in ((m["owner"], face), (m["neighbour"], face[:len(m["neighbour"])])):
                np.add.at(total, of, faces)
                np.add.at(n, of, 1)
                np.minimum.at(low, of, faces)
                np.maximum.at(high, of, faces)
            middles.append(total / n[:, None])
            size.append(np.linalg.norm(high - low, axis=1))
            speed.append(np.stack([v[f"velocity_{a}"] for a in "xyz"], axis=1))
        low, high = (np.array(p) for p in self.plan["facts"]["domain_mm"])
        return fg.CellFlow(np.concatenate(middles), np.concatenate(speed), np.concatenate(size), low, high)


def read_surface(path):
    """A legacy VTK surface as it was written: (points m, [corners of each face], {field: per face})."""
    tokens = Path(path).read_text(errors="replace").split("\n", 2)[2].split()
    points, faces, fields, i, cells = np.zeros((0, 3)), [], {}, 0, False
    while i < len(tokens):
        t = tokens[i]
        if t == "POINTS":
            n = int(tokens[i + 1])
            points = np.array(tokens[i + 3:i + 3 + 3 * n], float).reshape(-1, 3)
            i += 3 + 3 * n
        elif t in ("POLYGONS", "CELLS") and not faces:
            size = int(tokens[i + 2])
            flat = np.array(tokens[i + 3:i + 3 + size], int)
            k = 0
            while k < size:
                faces.append(flat[k + 1:k + 1 + flat[k]])
                k += flat[k] + 1
            i += 3 + size
        elif t in ("CELL_DATA", "POINT_DATA"):
            cells = t == "CELL_DATA"
            i += 2
        elif t == "FIELD":
            count = int(tokens[i + 2])
            i += 3
            for _ in range(count):
                name, wide, n = tokens[i], int(tokens[i + 1]), int(tokens[i + 2])
                if cells:
                    v = np.array(tokens[i + 4:i + 4 + wide * n], float)
                    fields[name] = v if wide == 1 else v.reshape(-1, wide)
                i += 4 + wide * n
        else:
            i += 1
    return points, faces, fields


def fields_of(job):
    """What can be drawn of a finished run now, and its bytes on disk."""
    case = Case(job)
    try:
        case.places()
        names = list(dict.fromkeys(CELLS + SKIN))
    except FieldError:
        names = list(SKIN)
    return names, cfd_engine.size_of(case.where)


def facts_of(job):
    """The bodies a run is of, by their exact shapes where it was solved as built."""
    facts = (cfd_engine._read(cfd_engine.folder(job) / "plan.json") or {}).get("facts")
    if not facts:
        raise FieldError(f"there is no airflow run {job!r} here")
    return {"keys": dict(zip(facts["bodies"], facts["keys"])) if facts["pose"] is None else None}
