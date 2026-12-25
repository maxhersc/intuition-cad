"""What each solver hands over for its result to be drawn later (`field_store.py`).

One call a solver, on the line after its answer is made: the arrays it already
holds, and the facts a picture has to say (settled or not, the pose, what was
estimated). Nothing here solves, and nothing here can cost an analysis its
answer: a fault only means there is no picture of it."""
import threading
import time
from collections import OrderedDict

import numpy as np

from . import field_foam, field_store, model, opcache

#: {design: {kind: (id, when)}}: what `show` draws when no result is named
_last = OrderedDict()
#: instants of one march that are kept: past it, every other one goes
MOST_INSTANTS = 80
_march = threading.local()


def _guarded(work):
    def call(*args, **kwargs):
        if field_store.folder() is None:
            return None
        try:
            id_ = work(*args, **kwargs)
            if id_:
                mine = _last.setdefault(model.doc().Name, {})
                mine[id_.split("-")[0]] = (id_, time.monotonic())
                _last.move_to_end(model.doc().Name)
                while len(_last) > 8:
                    _last.popitem(last=False)
            return id_
        except Exception as exc:       # noqa: BLE001 — never costs the analysis its answer
            return field_store.failed(exc)
    return call


def keys_of(names):
    """Each body's exact shape and place as built, by name. None for one that is gone."""
    return {n: (opcache.shape_key(model.shape_of(o)) if (o := model.find_body(n)) is not None else None)
            for n in names}


def last(*kinds):
    """(the id of this design's last result of one of *kinds*, whether its bodies have changed
    since), or (None, False). After a restart, the last one kept of the design as it is."""
    mine = _last.get(model.doc().Name, {})
    found = sorted((when, id_) for kind, (id_, when) in mine.items() if not kinds or kind in kinds)
    if found:
        return found[-1][1], changed(found[-1][1])
    for _, id_, _, _ in field_store.rows()[:400]:
        if (not kinds or id_.split("-")[0] in kinds) and not changed(id_, unsaid=True):
            return id_, False
    return None, False


def changed(id_, facts=None, unsaid=False):
    """Whether the design's bodies differ from those result *id_* is of. *unsaid*: what to
    answer for a result that does not say what it is of."""
    try:
        keys = (facts or (field_foam.facts_of(id_[7:]) if id_.startswith("fitted-") else
                          field_store.load(id_).facts)).get("keys")
    except (ValueError, OSError):
        return True
    return unsaid if not keys else keys_of(keys) != keys


def _facts(names, answer, fields, /, **more):
    return {"design": model.doc().Label, "bodies": list(names), "keys": keys_of(names), "fields": fields,
            "estimates": list(answer.get("estimates") or answer.get("guessed") or []),
            "summary": str(answer.get("summary") or "")[:400], **more}


def _solid(mdl, mesh, nodes=None):
    """A mesh of tetrahedra and whose each one is."""
    owner = mdl.region_body
    regions = list(mesh.regions)
    return {"nodes": mesh.nodes if nodes is None else nodes, "tets": mesh.tets, "tris": mesh.tris,
            "surfaces": mesh.surfaces if len(mesh.surfaces) == len(mesh.tris) else None,
            "tet_body": [owner.get(r, 0) for r in regions] if regions else [0] * len(mesh.tets)}


def _moves(mdl):
    """Where the analysis had each body: 4 x 4 from as built, or none for as built."""
    return np.array([np.eye(4).ravel() if m is None else _sixteen(m) for m in mdl.placing.moves])


def _sixteen(placement):
    return np.array(placement.toMatrix().A if hasattr(placement, "toMatrix") else placement.A, dtype=float)


@_guarded
def stress(mdl, setup, fields, out):
    conv = out.get("convergence") or {}
    return field_store.save("stress", _facts(
        mdl.names, out, ["von_mises", "displacement", "principal_max", "principal_min", "stress_xx",
                         "stress_yy", "stress_zz", "stress_xy", "stress_yz", "stress_zx"],
        query="stress", pose=mdl.placing.values, mesh_mm=out.get("mesh", {}).get("size_mm"),
        converged=conv.get("summary")),
        {**_solid(mdl, setup.mesh), "u": fields.u, "s": fields.s, "moves": _moves(mdl)})


@_guarded
def modes(kind, mdl, setup, found, out):
    """*found*: [(frequency in Hz or load factor, shape)], the lowest first."""
    return field_store.save(kind, _facts(
        mdl.names, out, ["shape"], query=kind, pose=mdl.placing.values, mesh_mm=out["mesh"].get("size_mm"),
        values=[float(v) for v, _ in found]),
        {**_solid(mdl, setup.mesh), "shapes": np.array([s for _, s in found], dtype=np.float32),
         "moves": _moves(mdl)})


def instant(t, temps):
    """One step of a march of temperatures, before it is known which mesh's will be the answer's."""
    if field_store.folder() is None:
        return
    if not hasattr(_march, "runs"):
        _march.runs = {}
    if t == 0:
        _march.runs[len(temps)] = [1, 0, []]
    run = _march.runs.get(len(temps))
    if run is None:
        return
    if run[1] % run[0] == 0:
        run[2].append((t, np.array(temps, dtype=np.float32)))
        if len(run[2]) > MOST_INSTANTS:
            run[2], run[0] = run[2][::2], run[0] * 2
    run[1] += 1


@_guarded
def heat(mdl, mesh, temps, out):
    march = out.get("transient") or {}
    runs, _march.runs = getattr(_march, "runs", {}), {}
    kept = runs.get(len(temps), [1, 0, []])[2] if march else []
    more = {}
    if kept:
        rows = {float(t): v for t, v in kept}
        rows[float(march["peak_at_s"])] = np.array(temps, dtype=np.float32)
        more = {"frame_t": sorted(rows), "frames": np.array([rows[t] for t in sorted(rows)])}
    return field_store.save("heat", _facts(
        mdl.names, out, ["temperature"], query="thermal", mesh_mm=out["mesh"]["size_mm"],
        peak_at_s=march.get("peak_at_s"), limits=[
            {"of": b["body"], "max": march["limit_c"], "ok": b.get("over_limit_from_s") is None,
             "passed_at_s": b.get("over_limit_from_s")} for b in march.get("bodies") or [] if march.get("limit_c") is not None],
        balances=out.get("heat_balance", {}).get("closes")),
        {**_solid(mdl, mesh), "temps": temps, **more})


@_guarded
def flow(setup, grid, got, out):
    """The box engine's cells: speeds at their middles, pressure, temperature, and the bodies."""
    speed = np.stack([0.5 * (np.take(u, range(grid["n"][a]), a) + np.take(u, range(1, grid["n"][a] + 1), a))
                      for a, u in enumerate(got.u)], axis=-1)
    arrays = {"speed": speed, "p": got.p, "solid": grid["solid"].astype(np.int16),
              **{f"edge_{'xyz'[a]}": e for a, e in enumerate(grid["edges"])}}
    fields = ["speed", "velocity_x", "velocity_y", "velocity_z", "pressure"]
    if setup.warms:
        arrays["temps"] = got.temp
        fields.append("temperature")
    small = max(0.02, 0.15 * float(min(grid["d"])))
    for b, shape in enumerate(setup.shapes):
        points, tris = shape.tessellate(small)
        arrays[f"skin_{b}_points"] = [(p.x, p.y, p.z) for p in points]
        arrays[f"skin_{b}_tris"] = tris
    return field_store.save("flow", _facts(
        setup.names, out, fields, query="flow", settled=bool(got.settled), swinging=bool(got.swinging),
        pose=out.get("pose"), stream=None if setup.stream() is None else [int(v) for v in setup.stream()],
        converged=(out.get("convergence") or {}).get("summary")), arrays)


@_guarded
def fitted(job):
    """A finished run of the fitted engine keeps its own files: they are read when it is drawn."""
    names, size = field_foam.fields_of(job)
    field_store.note(f"fitted-{job}", names, size)
    return f"fitted-{job}"


@_guarded
def coupled(world, first, t, series, said, out, asked):
    """The clock's signals, the temperatures of `heat` at instants, and which solved fields each run
    left. *asked*: {run: [{t_s, why, drawable}]} of those run `at` instants."""
    frames, _ = first
    names = list(series)
    arrays = {"t": t, "series": np.array([series[p] for p in names], dtype=float)}
    fields = []
    if world.heat:
        n = len(world.heat.nodes)
        pick = np.unique(np.linspace(0, len(frames) - 1, MOST_INSTANTS).round().astype(int))
        # the hottest moment is a moment that matters, and is kept as solved
        pick = np.union1d(pick, [int(np.argmax([f["temps"][:n].max() for f in frames]))])
        tets, owner = np.asarray(world.heat.tets), np.zeros(len(world.heat.tets), int)
        for b in range(len(world.heat.names) - 1, -1, -1):
            owner[np.isin(tets, world.heat.mine[b]).all(axis=1)] = b
        arrays.update(nodes=world.heat.nodes, tets=tets, tet_body=owner, frame_t=t[pick],
                      frames=np.array([frames[k]["temps"][:n] for k in pick], dtype=np.float32))
        fields.append("temperature")
    runs = {}
    for name, run in world.runs.items():
        rows = [{"result": a["drawable"]["result"], "fields": a["drawable"]["fields"],
                 "inputs": {said(w): v for w, v in zip(run.bound, key) if isinstance(v, float)}}
                for key, a in run.answers.items() if isinstance(a, dict) and a.get("drawable")]
        if rows:
            runs[name] = {"query": run.query, "solved": rows}
    for name, rows in asked.items():
        if name in runs:
            runs[name]["at"] = [{"t_s": r["t_s"], "why": r["why"], "result": r["drawable"]["result"]}
                                for r in rows if r.get("drawable")]
    bodies = [o.Label for o in model.bodies()]
    dynamics = next((i for i in field_store.said() if i.startswith("motion-")), None)
    return field_store.save("coupled", _facts(
        bodies, out, fields + ["motion"], query="coupled", names=[said(p) for p in names],
        units=[unit_of(p, world.records) for p in names],
        joints={p[1]: said(p) for p in names if p[0] == "joint" and len(p) == 2},
        heated=list(world.heat.names) if world.heat else [], runs=runs, dynamics=dynamics,
        limits=[{k: v.get(k) for k in ("of", "max", "min", "ok", "passed_at_s", "at_s")}
                for v in out["limits"]], status=out["status"], doubts=out["doubts"][:6]), arrays)


def unit_of(path, joints):
    """The unit of one of `coupled`'s names, or "" where only its author knows it."""
    if path[0] == "heat":
        return "°C"
    if path[0] == "joint":
        slides = (joints.get(path[1]) or {}).get("motion") == "slider"
        return ("mm" if slides else "deg") + ("/s" if path[-1] == "speed" and len(path) > 2 else "")
    return ""


def _held(t, when, values):
    """A controller's figure at each of *t*: what it last was, as it is held between its steps."""
    if not all(isinstance(v, (int, float)) for v in values) or not len(values):
        return None
    k = np.searchsorted(np.asarray(when, dtype=float), np.asarray(t, dtype=float) + 1e-9, "right") - 1
    return [float(values[i]) for i in np.clip(k, 0, len(values) - 1)]


@_guarded
def motion(bodies, export, series, out, joints, slides):
    """The dynamics engine's series, every one by its name, and what stood on what."""
    t, names, units, rows = series["t_s"], [], [], []

    def add(name, unit, values):
        if isinstance(values, list) and len(values) == len(t) and values and \
                all(isinstance(v, (int, float)) for v in values):
            names.append(name), units.append(unit), rows.append(values)
    values = {}
    for dof, row in series["joints"].items():
        record = joints.get(dof.split(":")[0], {})
        long = record.get("motion") == "slider" or dof.endswith(":slide")
        u, load = ("mm", "N") if long else ("deg", "N*m")
        for key, x in row.items():
            unit = {"value": u, "speed": f"{u}/s", "accel": f"{u}/s2"}.get(key, load)
            add(dof if key == "value" else f"{dof}.{key}", unit, x)
        values[dof] = row["value"]
    for key, row in (series.get("springs") or {}).items():
        turns = joints.get(key, {}).get("motion") not in (None, "slider")
        for part, x in row.items():
            add(f"{key}.spring_{part}", {"travel": "deg" if turns else "mm", "length": "mm"}.get(
                part, "N*m" if turns else "N"), x)
    for key, row in (series.get("actuators") or {}).items():
        long = joints.get(key, {}).get("motion") == "slider"
        for part, x in row.items():
            add(f"{key}.{part}", {"torque": "N" if long else "N*m", "current_a": "A"}.get(part, ""),
                [float(v) for v in x])
    ctl = series.get("controller") or {}
    for group in ("sensors", "commands"):
        for key, x in (ctl.get(group) or {}).items():
            add(f"{group[:-1]}.{key}", "", _held(t, ctl["t_s"], x))
    for key, points in (ctl.get("logs") or {}).items():
        points = [p for p in points if isinstance(p[1], (int, float))]
        if points:
            add(f"log.{key}", "", _held(t, *zip(*points)))
    add("tip_speed", "mm/s", series.get("tip_speed_mm_s"))
    add("energy", "J", series.get("energy_j"))
    add("work", "J", series.get("work_j"))
    arrays = {"t": t, "series": np.array(rows, dtype=float), "dofs": np.array(
        [values[d] for d in values], dtype=float)}
    bases = series.get("bases") or {}
    for i, track in enumerate(bases.values()):
        arrays[f"base_{i}"] = track
    return field_store.save("motion", _facts(
        bodies, out, ["motion"], query="motion", names=names, units=units, dofs=list(values), bases=list(bases),
        subtree={p["name"]: list(p.get("subtree") or []) for p in export["parts"] if p["base"]},
        status=out["status"], slides=slides, events=_events(out)), arrays)


def _events(out):
    """[{t_s, what}] of the moments of a motion that matter: what met, what lifted, what hit its stop,
    and each joint's largest load."""
    rows = [{"t_s": c["t_s"], "what": f"{' and '.join(c['parts'])}: {c['verdict']}"}
            for c in out.get("contacts") or [] if c.get("verdict") in ("collision", "touch")]
    for name, base in (out.get("bases") or {}).items():
        if isinstance(base, dict) and base.get("lifts_off_t_s") is not None:
            rows.append({"t_s": base["lifts_off_t_s"], "what": f"{name} leaves the table"})
    for spring in out.get("springs") or []:
        rows += [{"t_s": t, "what": f"{spring['joint']} reaches its {end} stop"}
                 for end, t in (spring.get("reached_stop") or {}).items() if t is not None]
    rows += [{"t_s": j["load_peak_t_s"], "what": f"largest load on {j['joint']}"} for j in out["joints"]]
    return rows[:24]
