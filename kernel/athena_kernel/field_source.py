"""Kept results as things that can be drawn: what fields each has, its surface and its cuts
at an instant, and what must be said about it. Reads records (`field_store.py`) and finished
airflow runs (`field_foam.py`); never solves."""
import numpy as np

from . import field_foam, field_geometry as fg, field_store
from .field_scale import FIELDS
from .field_store import FieldError

#: names people use for the same field
ALSO = {"stress": "von_mises", "temp": "temperature", "heat": "temperature", "velocity": "speed",
        "mises": "von_mises", "deflection": "displacement", "wall_shear": "friction", "mode": "shape"}


def open_(id_):
    """The result *id_* names, ready to draw."""
    id_ = str(id_).strip()
    if id_.startswith("fitted-"):
        return Foam(id_)
    rec = field_store.load(id_)
    kind = rec.facts["kind"]
    if kind == "flow":
        return Boxes(rec)
    if "nodes" in rec:
        return Solid(rec)
    raise FieldError(f"{id_} is of `{kind}`: it has no field to colour a part with. `graph` draws its series, "
                     f"`replay` its movement" + _runs_words(rec.facts))


def _runs_words(facts):
    rows = [f"{name} at {', '.join(f'{k} = {v:g}' for k, v in s['inputs'].items()) or 'its inputs'}: {s['result']}"
            for name, run in (facts.get("runs") or {}).items() for s in run["solved"]]
    return ("; what its runs solved can be: " + "; ".join(rows[:12])) if rows else ""


class _Source:
    #: instants it holds, or None
    times = None
    pose = None
    flat_axis = None

    def field(self, name):
        name = str(name or self.fields[0]).strip().lower().replace(" ", "_")
        name = ALSO.get(name, name)
        if name not in self.fields:
            raise FieldError(f"{self.id} has no field {name!r}; it has {', '.join(self.fields)}")
        return name

    def words(self):
        """What a picture of it must say beside its numbers."""
        said = []
        f = self.facts
        if f.get("settled") is False:
            said.append("NOT SETTLED: do not trust it")
        if f.get("status") not in (None, "measured", "MEASURED"):
            said.append(str(f["status"]))
        if f.get("doubts"):
            said.append("IN DOUBT")
        if f.get("balances") is False:
            said.append("HEAT DOES NOT BALANCE")
        return said

    def notes(self):
        f, said = self.facts, []
        if f.get("mesh_mm"):
            said.append(f"elements of {f['mesh_mm']:g} mm")
        if f.get("swinging"):
            said.append("the mean of a flow that swings")
        if f.get("estimates"):
            said.append("rests on estimates")
        if f.get("pose"):
            said.append("posed " + ", ".join(f"{k} {v:g}" for k, v in list(f["pose"].items())[:3]))
        return said


class Solid(_Source):
    """Stress, temperature, or shapes of movement on a mesh of tetrahedra."""

    def __init__(self, rec):
        self.id, self.rec, self.facts = rec.id, rec, rec.facts
        self.fields = [f for f in rec.facts["fields"] if f in FIELDS]
        self.nodes = rec["nodes"].astype(float)
        self.tets, self.tet_body = rec["tets"].astype(np.int64), rec["tet_body"].astype(np.int64)
        self.bodies = list(rec.facts.get("heated") or rec.facts["bodies"])
        self.node_body = np.zeros(len(self.nodes), dtype=np.int64)
        for b in range(len(self.bodies) - 1, -1, -1):
            self.node_body[self.tets[self.tet_body == b].ravel()] = b
        if "tris" in rec:
            self.tris, self.surfaces = rec["tris"].astype(np.int64), rec["surfaces"] if "surfaces" in rec else None
        else:
            self.tris, self.surfaces = _outside(self.tets, self.tet_body), None
        self.u = rec["u"].astype(float) if "u" in rec else None
        if "frame_t" in rec:
            self.times, self._frames = rec["frame_t"].astype(float), rec["frames"]
        self.moves = rec["moves"].astype(float).reshape(-1, 4, 4) if "moves" in rec else None
        self._s = None

    @property
    def shapes(self):
        """[(frequency in Hz or load factor)] of its modes."""
        return self.facts.get("values") if "shapes" in self.rec else None

    def values(self, field, t=None, mode=1):
        """The field at every node; at *t* straight between the instants either side."""
        if field == "temperature":
            if self.times is None or t is None:
                return self.rec["temps"].astype(float) if "temps" in self.rec else self._frames[-1].astype(float)
            i = int(np.clip(np.searchsorted(self.times, t, "right") - 1, 0, max(len(self.times) - 2, 0)))
            j = min(i + 1, len(self.times) - 1)
            wide = self.times[j] - self.times[i]
            f = min(max((t - self.times[i]) / wide, 0.0), 1.0) if wide else 0.0
            return self._frames[i].astype(float) * (1 - f) + self._frames[j] * f
        if field == "displacement":
            return np.linalg.norm(self.u, axis=1)
        if field == "shape":
            u = self.move(mode)
            return np.linalg.norm(u, axis=1)
        if self._s is None:
            self._s = self.rec["s"].astype(float)
        xx, yy, zz, xy, yz, zx = self._s.T
        if field == "von_mises":
            return np.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3 * (xy ** 2 + yz ** 2 + zx ** 2))
        if field.startswith("stress_"):
            return self._s[:, ("xx", "yy", "zz", "xy", "yz", "zx").index(field[7:])]
        whole = np.stack([xx, xy, zx, xy, yy, yz, zx, yz, zz], axis=1).reshape(-1, 3, 3)
        return np.linalg.eigvalsh(whole)[:, 2 if field == "principal_max" else 0]

    def move(self, mode=1):
        """How every node moves, mm; a mode's own size means nothing, so its largest is 1."""
        if "shapes" in self.rec:
            all_ = self.rec["shapes"]
            if not 1 <= mode <= len(all_):
                raise FieldError(f"`mode` is 1 to {len(all_)} here")
            u = all_[mode - 1].astype(float)
            return u / max(float(np.linalg.norm(u, axis=1).max()), 1e-30)
        return self.u

    def _bodies(self, names):
        return None if names is None else [i for i, b in enumerate(self.bodies) if b in names]

    def surface(self, field, bodies=None, t=None, scale=0.0, mode=1, carry=None):
        """The outside of its bodies. *carry* {body: 4 x 4}: where each has moved to since built."""
        out = []
        v = self.values(field, t, mode)
        chosen = self._bodies(bodies)
        for b in (range(len(self.bodies)) if chosen is None else chosen) if carry else (chosen,):
            p = fg.skin(self.nodes, self.tris, self.surfaces, {"v": v}, self.node_body,
                        [b] if carry else b)
            if not len(p["tris"]):
                continue
            u = self.move(mode)
            p["built"] = p["points"]
            if scale and u is not None:
                p["points"] = p["points"] + scale * u[p["node"]]
            if carry:
                p["points"] = _carried(p["points"], carry.get(self.bodies[b]))
            out.append(p)
        return out

    def cut(self, field, axis, at, bodies=None, t=None, mode=1, **_):
        chosen = self._bodies(bodies)
        keep = None if chosen is None else np.isin(self.tet_body, chosen)
        return fg.cut_tets(self.nodes, self.tets, axis, at, {"v": self.values(field, t, mode)}, keep)

    def box(self, bodies=None):
        chosen = self._bodies(bodies)
        p = self.nodes[self.tets[slice(None) if chosen is None else np.isin(self.tet_body, chosen), :4]].reshape(-1, 3)
        if not len(p):
            raise FieldError(f"{self.id} has none of those bodies; it has {', '.join(self.bodies)}")
        return p.min(axis=0), p.max(axis=0)

    def notes(self):
        return ([f"{len(self.tets):,} tetrahedra"] if not self.facts.get("mesh_mm") else []) + super().notes()


def _carried(points, m):
    if m is None:
        return points
    return points @ m[:3, :3].T + m[:3, 3]


def _outside(tets, body):
    """The six-node triangles that belong to one tetrahedron, or lie between two bodies."""
    faces = np.array([[0, 2, 1, 6, 5, 4], [0, 1, 3, 4, 9, 7], [1, 2, 3, 5, 8, 9], [2, 0, 3, 6, 7, 8]])
    tris = tets[:, faces].reshape(-1, 6)
    own = np.repeat(body, 4)
    key = np.sort(tris[:, :3], axis=1)
    _, first, back, count = np.unique(key, axis=0, return_index=True, return_inverse=True, return_counts=True)
    back = back.ravel()
    lone = count[back] == 1
    order = np.argsort(back, kind="stable")
    twin = np.zeros(len(tris), bool)
    a, b = order[:-1], order[1:]
    apart = (back[a] == back[b]) & (own[a] != own[b])
    twin[a[apart]] = twin[b[apart]] = True
    return tris[lone | twin]


class _Air(_Source):
    """A flow round bodies: cuts of the fluid, its bodies' skins, its paths."""

    def slice_axis(self):
        """The way across which the picture says most: never along the stream."""
        if self.flat_axis is not None:
            return self.flat_axis
        way = None if self.stream is None else int(np.abs(self.stream).argmax())
        return 0 if way == 1 else 1

    def notes(self):
        return [f"{self.cells:,} cells"] + super().notes()


class Boxes(_Air):
    def __init__(self, rec):
        self.id, self.rec, self.facts = rec.id, rec, rec.facts
        self.fields = [f for f in rec.facts["fields"] if f in FIELDS]
        self.bodies, self.stream = list(rec.facts["bodies"]), rec.facts.get("stream")
        self.edges = [rec[f"edge_{a}"].astype(float) for a in "xyz"]
        self.solid = rec["solid"]
        self.cells = int(self.solid.size)
        self.low, self.high = (np.array([e[i] for e in self.edges]) for i in (0, -1))
        thin = int(np.argmin(self.solid.shape))
        if self.solid.shape[thin] <= 2 and (self.stream is None or not self.stream[thin]):
            self.flat_axis = thin

    def _of(self, field):
        if field == "pressure":
            return self.rec["p"].astype(float)
        if field == "temperature":
            return self.rec["temps"].astype(float)
        u = self.rec["speed"].astype(float)
        return np.linalg.norm(u, axis=3) if field == "speed" else u[..., "xyz".index(field[-1])]

    def cut(self, field, axis, at, flow=False, **_):
        values = {"v": self._of(field)}
        if flow:
            values.update({f"u{a}": self._of(f"velocity_{'xyz'[a]}") for a in range(3)})
        return fg.cut_boxes(self.edges, axis, at, values, self.solid,
                            inside=("v",) if field == "temperature" else ())[0]

    def skins(self):
        """The bodies as they are, not as they were cut into boxes: [(name, points, tris)]."""
        return [(n, self.rec[f"skin_{b}_points"].astype(float).reshape(-1, 3),
                 self.rec[f"skin_{b}_tris"].astype(np.int64).reshape(-1, 3)) for b, n in enumerate(self.bodies)
                if f"skin_{b}_points" in self.rec]

    def surface(self, field, bodies=None, **_):
        got = []
        for b, name in enumerate(self.bodies):
            if bodies is None or name in bodies:
                p = fg.skin_of_boxes(self.edges, self.solid, b, {"v": self._of(field)})
                if len(p["tris"]):
                    got.append(p)
        return got

    def flow(self):
        return fg.BoxFlow(self.edges, self.rec["speed"].astype(float), self.solid)

    def box(self, bodies=None):
        p = [q for n, q, _ in self.skins() if bodies is None or n in bodies]
        if not p:
            return self.low, self.high
        p = np.concatenate(p)
        return np.maximum(p.min(axis=0), self.low), np.minimum(p.max(axis=0), self.high)


class Foam(_Air):
    def __init__(self, id_):
        self.id = id_
        self.run = field_foam.Case(id_[len("fitted-"):])
        facts = self.run.plan["facts"]
        self.fields, _ = field_foam.fields_of(id_[len("fitted-"):])
        self.facts = {"kind": "flow", "bodies": list(facts["names"].values()), "settled": self.run.settled,
                      "estimates": facts["estimates"][0], "pose": facts["pose"],
                      "keys": dict(zip(facts["bodies"], facts["keys"])) if facts["pose"] is None else None}
        self.bodies, self.stream = self.facts["bodies"], self.run.plan.get("stream")
        self.low, self.high = (np.array(v, dtype=float) for v in facts["domain_mm"])
        flat = self.run.plan["meshes"][-1].get("flat")
        self.flat_axis = flat["axis"] if flat else None
        self.cells = self.run.result["meshes"][-1]["cells"]
        self._skins = None

    def _all(self):
        if self._skins is None:
            self._skins = [p for p in (self.run.skin(k) for k in self.run.names) if p is not None]
        return self._skins

    def cut(self, field, axis, at, flow=False, **_):
        if field == "friction":
            raise FieldError("friction is on the skin only: leave out `section`")
        got = self.run.cut(axis, at)
        got["values"] = {"v": got["values"].get(field, np.zeros(0)), **({
            f"u{a}": got["values"][f"velocity_{'xyz'[a]}"] for a in range(3)} if flow and len(got["tris"]) else {})}
        return got

    def skins(self):
        return [(p["body"], p["points"], p["tris"]) for p in self._all()]

    def surface(self, field, bodies=None, **_):
        out = []
        for p in self._all():
            if bodies is None or p["body"] in bodies:
                if field not in p["values"]:
                    raise FieldError(f"{field} is not on the skin: give a `section`")
                out.append({**p, "values": {"v": p["values"][field]}})
        return out

    def flow(self):
        return self.run.flow()

    box = Boxes.box
