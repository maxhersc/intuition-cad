"""What a fluid does to a body, as another solve's load (docs/sim/links.md).

`flow` leaves the push, rub and heat of its last answer here, face by face of its own cells, as the
design's last `flow` (`kept_results`). `stress` and `buckling` take it as the load {"from": "flow"}: the
forces go to the triangles of their mesh by `surface_map`, with the total force and moment kept. A
finished fitted run is on disk, so {"from": "flow", "job": id} takes that one whenever it is asked.
`thermal` takes the same as a `convection` entry: h and air temperature by place, from a box flow.

A body goes with its forces: solved at one pose and stressed at another, they turn with it."""
from __future__ import annotations

import numpy as np

from . import fem, kept_results, mechanics, model, opcache, surface_map
from .stress_inputs import NotMeasured

WORDS = ("the fluid's load is taken as it lay on the undeformed shape, and does not change as the body bends; its "
         "pressure counts from that at the flow's openings, so a hollow part's inside is at that pressure too")
BIG = 1_000_000                 # cells past which a flow's fields are not kept to be asked for its heat


def _matrix(placement):
    return np.eye(4) if placement is None else np.array(placement.toMatrix().A, float).reshape(4, 4)


def _moves(names, pose):
    """{body: 4 x 4, how the pose moved it from where the design has it}."""
    if pose is None:
        return {n: np.eye(4) for n in names}
    part = pose.scene.part
    return {n: _matrix(None if part.get(n) is None else pose.motions[part[n]]) for n in names}


def _span(shape):
    b = model.bbox(shape)
    return np.array([[b.XMin, b.YMin, b.ZMin], [b.XMax, b.YMax, b.ZMax]])


def _images(span, lo, hi, symmetric):
    """([(axis, at)] planes the body is cut in half by, [words] where it runs out of the domain with
    no such reason): what stands beyond a symmetry side is the mirror image of what is inside."""
    planes, out = [], []
    size = max(float(np.max(hi - lo)), 1e-9)
    for a in range(3):
        for end, side in ((0, lo[a]), (1, hi[a])):
            past = (side - span[0][a]) if end == 0 else (span[1][a] - side)
            if past <= 1e-6 * size:
                continue
            if (a, end) in symmetric and abs(span[:, a].mean() - side) < 1e-3 * (span[1][a] - span[0][a]):
                planes.append((a, float(side)))
            else:
                out.append(f"it runs {past:.4g} mm past the domain's {'min' if end == 0 else 'max'} {'xyz'[a]} side, "
                           f"and that part is given no load")
    return planes, out


def keep_box(setup, solver, out):
    """The last box flow, ready to be asked for."""
    from . import voxel_flow as vf
    kept_results.keep("flow", setup.names, engine="box", setup={
        "lo": setup.lo, "hi": setup.hi, "room": setup.inlet, "expansion": setup.expansion,
        "symmetric": {at for at, kind in setup.sides.items() if kind == vf.SLIP}},
        moves=_moves(setup.names, setup.pose), spans={n: _span(s) for n, s in zip(setup.names, setup.shapes)},
        answer=_told(out), skins={n: _skin(setup, solver, b) for b, n in enumerate(setup.names)},
        films=_films(setup, solver) if solver.case.solid.size > BIG and setup.warms else None,
        solver=solver if solver.case.solid.size <= BIG else None)


def _told(out):
    return {"settled": out.get("settled"), "warnings": list(out.get("warnings") or []),
            "said": {r["body"]: r["words"] for r in (out.get("convergence") or {}).get("bodies", []) if r.get("words")}}


def _skin(setup, solver, b):
    got = solver.skin(b)
    if got is None:
        return None
    return {"centres": got["centres"] * 1e3 + setup.lo, "normals": got["normals"], "areas": got["areas"] * 1e6,
            "forces": got["forces"], "total": got["forces"].sum(0), "moment": got["moment"] * 1e3 + np.cross(setup.lo, got["forces"].sum(0))}


def _films(setup, solver):
    return {setup.names[b]: v for b, v in solver.films().items()}


def keep_fitted(out):
    """The last finished fitted run."""
    if out.get("measured") and (out.get("job") or {}).get("id"):
        kept_results.keep("flow", [r["body"] for r in out["bodies"]], engine="fitted", job=out["job"]["id"],
                          answer=_told(out))


def _fitted(job, told=None):
    """The kept form of a finished fitted run, read off its folder."""
    from . import cfd_engine, fitted
    try:
        said = cfd_engine.look(job)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    if said is None or said["state"] not in cfd_engine.ENDED or cfd_engine.result(job) is None:
        raise NotMeasured(f"the flow run {job} " + ("is not here" if said is None else
                          f"has no answer yet ({said['state']}): flow(job=\"{job}\") says how far it is"))
    plan = cfd_engine._read(cfd_engine.folder(job) / "plan.json")
    facts = plan["facts"]
    if told is None:
        told = _told(fitted.answer(plan, cfd_engine.result(job), {"id": job}))
    scene = mechanics.Scene()
    pose = scene.at(facts["pose"]) if facts.get("pose") else None
    now = pose.shapes() if pose else {o.Label: model.shape_of(o) for o in model.bodies()}
    lo, hi = (np.array(v) for v in facts["domain_mm"])
    skins, spans, changed, symmetric = {}, {}, set(), {}
    for b, name in enumerate(facts["bodies"]):
        if name not in now:
            continue
        spans[name] = _span(now[name])
        if opcache.shape_key(now[name]) != facts["keys"][b]:
            changed.add(name)
        symmetric[name] = {("xyz".index(a), e) for a in facts["halved"].get(f"b{b}", []) for e in (0, 1)}
        got = fitted.skin(job, name)
        if got is None:
            continue
        size = np.linalg.norm(got["areas"], axis=1)
        forces = got["p"][:, None] * got["areas"] * 1e-6 + got["shear"] * size[:, None] * 1e-6
        # the run's own figures are its mean over the last steps, and its friction is worked out apart
        # from the skin's (28 % more on a block of nine faces a side): they are what is kept
        own = cfd_engine.result(job)["meshes"][-1]["bodies"][f"b{b}"]
        skins[name] = {"centres": got["centres"], "normals": -got["areas"] / np.maximum(size, 1e-300)[:, None],
                       "areas": size, "forces": forces, "total": np.add(own["pressure_n"], own["friction_n"]),
                       "moment": np.array(own["moment_nm"]) * 1e3}
    return {"engine": "fitted", "job": job, "names": facts["bodies"], "skins": skins, "spans": spans, "changed": changed,
            "setup": {"lo": lo, "hi": hi, "symmetric": symmetric}, "moves": _moves(facts["bodies"], pose), "answer": told}


def last_flow(value, who):
    """The `flow` that {"from": "flow", "job"?} means."""
    if str(value.get("from")).strip().lower() != "flow":
        raise NotMeasured(f"{who}: `from` is \"flow\"")
    if value.get("job"):
        return _fitted(str(value["job"]))
    kept, _ = kept_results.last("flow")
    if kept is None:
        raise NotMeasured(f"{who} is of the last `flow` of this design, and there has been none since the CAD kernel "
                          f"started: run `flow` first (a finished fitted run is also there by its `job`)")
    if kept["engine"] == "fitted":
        return _fitted(kept["job"], kept["answer"])
    now = kept_results._keys(kept["names"])
    return {**kept, "changed": {n for n in kept["names"] if now[n] != kept["keys"][n]}, "live": kept}


def _laid(kept, name, move, amounts=()):
    """(faces, forces, total, moment, [amounts], notes) of one body in the world the asker has it in."""
    skin, notes = kept["skins"][name], []
    symmetric = kept["setup"]["symmetric"]
    symmetric = symmetric.get(name, set()) if isinstance(symmetric, dict) else symmetric
    planes, past = _images(kept["spans"][name], kept["setup"]["lo"], kept["setup"]["hi"], symmetric)
    faces = {k: skin[k] for k in ("centres", "normals", "areas")}
    forces, total, moment, more = skin["forces"], skin["total"], skin["moment"], [np.asarray(a) for a in amounts]
    for axis, at in planes:
        flip, over = np.ones(3), np.zeros(3)
        flip[axis], over[axis] = -1, 2 * at
        more = [np.concatenate([m, m]) for m in more]
        faces, forces = surface_map.mirrored(faces, forces, at, axis)
        # a moment's image turns the other way round, about the origin's own image
        moment = moment - flip * moment + np.cross(over, flip * total)
        total = total + flip * total
        notes.append(f"{name}: the flow was solved beside a symmetry side through its middle, and the load on the other "
                     f"half is the mirror image")
    notes += [f"{name}: {w}" for w in past]
    turn = move @ np.linalg.inv(kept["moves"][name])
    if not np.allclose(turn, np.eye(4), atol=1e-9):
        r, t = turn[:3, :3], turn[:3, 3]
        faces = {"centres": faces["centres"] @ r.T + t, "normals": faces["normals"] @ r.T, "areas": faces["areas"]}
        moment, total, forces = r @ moment + np.cross(t, r @ total), r @ total, forces @ r.T
        notes.append(f"{name}: it stands elsewhere here than in the flow, and its load has gone with it")
    if name in kept["changed"]:
        notes.append(f"{name} has changed since that flow, whose load is laid on it as it is now: right when only its "
                     f"inside changed, else run `flow` again")
    return faces, forces, total, moment, more, notes


def _heat_of(kept):
    """{body: (W/K, W) of its faces} (`voxel_flow.Solver.films`), worked out when first asked for."""
    if kept["engine"] == "fitted":
        raise NotMeasured("the fitted engine carries no heat, so it has no cooling to give: solve the flow with "
                          "`engine: \"box\"`")
    live = kept["live"]
    if live.get("films") is None:
        solver = live.get("solver")
        if solver is None:
            raise NotMeasured(f"that flow had more than {BIG:,} cells and no heat in it, so its fields were not kept: "
                              f"give it its `heat`, or a larger `cell_mm`")
        live["films"] = {live["names"][b]: v for b, v in solver.films().items()}
        live["solver"] = None                   # nothing more is asked of it
    return live["films"]


def cool(setup, value, who):
    """[(body, triangles of the mesh, W/K on each, W on each, notes)]: what the last `flow` takes
    from each body's skin: `W/K * T - W` where the skin is at T."""
    kept, mdl = last_flow(value, who), setup.model
    films, skin, out = _heat_of(kept), Skin(mdl, setup.mesh), []
    for b, name in enumerate(mdl.names):
        if kept["skins"].get(name) is None or b not in skin.of:
            continue
        faces, _, _, _, more, notes = _laid(kept, name, _matrix(mdl.placing.moves[b]), films[name])
        tris = skin.of[b]
        try:
            lay = surface_map.Map(faces, tris)
        except ValueError:
            raise NotMeasured(f"{who}: the skin of {name} in that flow lies nowhere on it as it is here") from None
        got = [lay.carry(m) for m in more]
        on = lay.wet
        out.append((name, tris["index"][on], got[0][on], got[1][on], notes))
    if not out:
        raise NotMeasured(f"{who}: that flow ({', '.join(kept['names'])}) had none of the bodies here in its cells "
                          f"({', '.join(mdl.names)})")
    more = []
    left = [n for n in mdl.names if n not in {r[0] for r in out}]
    if left:
        more.append(f"{', '.join(left)}: not in that flow's cells, so not cooled by it")
    if kept["answer"]["settled"] is False:
        more.append("the flow behind this cooling HAD NOT SETTLED: do not trust it, or what follows from it")
    if kept["setup"]["expansion"]:
        more.append("heat drove that flow, and its speeds are kept as they were: right near the temperatures it had, less so "
                    "the further the bodies are from them")
    return out, more + [f"flow: {w}" for w in kept["answer"]["warnings"] if not w.startswith("the flow had not settled")]


class Skin:
    """The outside of each meshed body: its triangles, where they are and which way they look."""

    def __init__(self, mdl, mesh):
        sides = fem.element_faces(mesh, range(len(mesh.tris)))
        nodes = np.array(mesh.nodes, float)
        self.of = {}
        single = [(t, s[0][0]) for t, s in sides.items() if len(s) == 1]
        if not single:
            raise NotMeasured("the mesh has no outside")
        t, e = (np.array(v) for v in zip(*single))
        tris, tets = np.array(mesh.tris)[t], np.array(mesh.tets)[e]
        a, b, c = (nodes[tris[:, k]] for k in range(3))
        way = np.cross(b - a, c - a)
        away = a - nodes[tets[:, :4]].mean(1)
        way *= np.sign((way * away).sum(1))[:, None]
        size = np.linalg.norm(way, axis=1)
        owner = np.array([mdl.region_body[mesh.regions[i]] for i in e]) if mesh.regions else np.zeros(len(e), int)
        for body in set(owner.tolist()):
            m = (owner == body) & (size > 0)
            self.of[body] = {"index": t[m], "tris": tris[m], "centres": nodes[tris[m][:, 3:]].mean(1),
                             "normals": way[m] / size[m][:, None], "areas": size[m] / 2}


def put(setup, value, who="a load"):
    """({node: N} of the fluid's push on the meshed bodies, total N, sizes added up, wetted mm2, rows,
    notes): the load {"from": "flow"} on a `stress.Setup`."""
    kept, mdl = last_flow(value, who), setup.model
    skin, forces, rows, notes = Skin(mdl, setup.mesh), {}, [], []
    total, gross, area = np.zeros(3), 0.0, 0.0
    both = [n for n in mdl.names if kept["skins"].get(n) is not None]
    if not both:
        raise NotMeasured(f"{who}: that flow ({', '.join(kept['names'])}) had none of the bodies here in its cells "
                          f"({', '.join(mdl.names)})")
    for name in both:
        b = mdl.names.index(name)
        faces, f, whole, moment, _, said = _laid(kept, name, _matrix(mdl.placing.moves[b]))
        tris = skin.of.get(b)
        if tris is None:
            continue
        try:
            lay = surface_map.Map(faces, tris)
        except ValueError:
            raise NotMeasured(f"{who}: the skin of {name} in that flow lies nowhere on it as it is here") from None
        got, how = lay.force(f, moment, whole)
        for tri, push in zip(tris["tris"], got):
            if push.any():
                fem.add_forces(forces, {int(n): tuple(push / 3) for n in tri[3:]})
        total += got.sum(0)
        gross += float(np.linalg.norm(got, axis=1).sum())
        area += float(lay.areas.sum())
        rows.append({"body": name, "from": "flow", "force_n": [float(f"{v:.6g}") for v in how["force_n"]],
                     "moment_nmm": [float(f"{v:.6g}") for v in how["moment_nmm"]],
                     "force_lost_n": float(f"{how['force_off_n']:.2g}"), "moment_lost_nmm": float(f"{how['moment_off_nmm']:.2g}"),
                     "faces": len(f), "triangles": int(lay.wet.sum()), "face_mm": round(float(np.median(np.sqrt(faces["areas"]))), 4),
                     "farthest_mm": round(lay.apart, 4), "added_to_keep_the_moment": float(f"{how['put_right']:.2g}")})
        notes += said
        if how["put_right"] > 0.1:
            notes.append(f"{name}: keeping the moment took {100 * how['put_right']:.0f} % more force than the flow's own: its "
                         f"cells are coarse beside the body, so where the load lies is rough (the totals are kept)")
        if kept["answer"]["said"].get(name):
            notes.append(f"the flow behind this load: {kept['answer']['said'][name]}")
    left = [n for n in mdl.names if n not in both]
    if left:
        notes.append(f"{', '.join(left)}: not in that flow's cells, so with no load from it")
    if kept["answer"]["settled"] is False:
        notes.insert(0, "the flow behind this load HAD NOT SETTLED: do not trust it, or what follows from it")
    notes += [f"flow: {w}" for w in kept["answer"]["warnings"] if not w.startswith("the flow had not settled")]
    return forces, total, gross, area, rows, notes
