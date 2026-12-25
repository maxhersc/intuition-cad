"""`thermal`'s problem on its own solver (`heat_solver.py`): what `thermal.Case` states,
with contact resistance, radiation, streams, infill, conductivity by direction or
temperature, and time (docs/sim/cooling.md)."""
from __future__ import annotations

import time

import numpy as np

from . import air_load, fem, field_keep, heat_solver as hs, infill as infill_module
from . import thermal_more_inputs as tm
from .stress import _r
from .stress_inputs import NotMeasured, stated

#: Points of a history an answer lists.
HISTORY = 25


class More:
    """The stated extras of a `thermal.Case`, read once."""

    def __init__(self, mdl, radiation=None, contacts=None, streams=None, transient=None,
                 infill=None, materials=None, source=None, density=None, cp=None):
        self.mdl, self.source = mdl, source
        self.radiation = [(sel, mdl.faces(sel, "a radiation's `faces`"), e, ambient)
                          for sel, e, ambient in tm.parse_radiation(radiation, source)]
        self.contacts = tm.parse_contacts(contacts, mdl.names, source)
        self.streams = [{**s, "refs": mdl.faces(s["faces"], "a stream's `faces`")}
                        for s in tm.parse_streams(streams, source)]
        self.transient = None if transient is None else tm.Transient(transient)
        own = [(materials or {}).get(name) or {} for name in mdl.names]
        self.infill = [spec.get("infill") or (infill if b == 0 else None)
                       for b, spec in enumerate(own)]
        self.capacity = self._capacity(own, density, cp) if self.transient else None

    @property
    def sinks(self):
        return bool(self.radiation or self.streams)

    @property
    def any(self):
        return bool(self.sinks or self.contacts or self.transient or any(self.infill))

    def _capacity(self, own, density, cp):
        """Per body [(density figure, cp figure)]."""
        from .stress import body_densities
        rows, missing = [], []
        given = [None if spec.get("density_g_cm3") is None else
                 stated(spec["density_g_cm3"], spec.get("density_source") or spec.get("source") or self.source,
                        "density_g_cm3", "g/cm3") for spec in own]
        shared = None if density[0] is None else stated(
            density[0], density[1] or self.source, "density_g_cm3", "g/cm3")
        dens = body_densities(self.mdl, shared, "a temperature over time", given)
        for name, spec, (rho, words), mine in zip(self.mdl.names, own, dens, given):
            value, src = ((spec["cp_j_kgk"], spec.get("cp_source") or spec.get("source"))
                          if spec.get("cp_j_kgk") is not None else cp)
            if value is None:
                missing.append(name)
                continue
            tag = (mine or shared or (0, "kernel"))[1]
            rows.append(((rho, tag, words), stated(value, src or self.source, "cp_j_kgk",
                                                   "J/(kg K)")))
        if missing:
            raise NotMeasured(f"a temperature over time needs `cp_j_kgk` (heat capacity, J/(kg K)) "
                              f"of {', '.join(missing)}")
        return rows

    def figures(self):
        out = {}
        for n, (_, _, e, _) in enumerate(self.radiation):
            out[f"radiation[{n}].emissivity"] = e
        for _, _, _, figures in self.contacts:
            out.update(figures)
        for s in self.streams:
            out.update(s["figures"])
        for name, row in zip(self.mdl.names, self.capacity or ()):
            for key, figure in zip(("density_g_cm3", "cp_j_kgk"), row):
                out[f"materials[{name}].{key}" if self.mdl.several else key] = figure
        return out

    def assumptions(self):
        said = []
        if self.radiation:
            said.append(tm.RADIATION_ASSUMPTION)
        if self.streams:
            said.append(tm.STREAM_ASSUMPTION)
            said += sorted({s["fluid"].words for s in self.streams})
        if self.transient:
            said.append(tm.TIME_ASSUMPTION)
        if any(self.infill):
            said.append(tm.INFILL_ASSUMPTION)
        return said


def _infill(more, mesh, regions, owner, figures):
    """Per element, the factors on k and on heat capacity of the bodies printed with infill,
    and what is to be said of them."""
    k_scale, c_scale, words, estimates = np.ones(len(mesh.tets)), np.ones(len(mesh.tets)), [], []
    for b, spec in enumerate(more.infill):
        if not spec:
            continue
        spec = dict(spec)
        core, src = spec.pop("k_w_mk", None), spec.pop("k_source", None)
        # the wall and the percent are read by `infill.py`; its modulus plays no part here
        try:
            got = infill_module.parse(spec, 1.0, None, more.source)
        except infill_module.InfillError as exc:
            raise NotMeasured(str(exc)) from None
        share = infill_module.depths(mesh, got["wall_mm"])[1]
        phi, name = got["fraction"], more.mdl.names[b]
        if core is not None:
            figure = stated(core, src or spec.get("source") or more.source, "infill.k_w_mk",
                            "W/(m K)")
            ratio = figure[0] / figures[b]["k"][0]
            if figure[1] == "guess":
                estimates.append("infill.k_w_mk")
            said = f"{figure[0]:g} W/(m K) ({figure[2]})"
        else:
            ratio = 2 * phi / (3 - phi)
            estimates.append("infill.k_w_mk")
            said = (f"{ratio:.3g} of the solid's conductivity: calculated, an ESTIMATE, the most a "
                    f"porous solid the same in every direction can conduct (Hashin-Shtrikman, "
                    f"2p / (3 - p)); give `infill.k_w_mk` to use a measured one")
        mine = owner[regions] == b
        k_scale[mine] = (share + (1 - share) * ratio)[mine]
        c_scale[mine] = (share + (1 - share) * phi)[mine]
        words.append(f"{name}: {100 * phi:g} % infill deeper than {got['wall_mm']:.3g} mm, conducting "
                     + said)
    return k_scale, c_scale, words, estimates


class Built:
    """The problem on a mesh: the matrices, and which rows of it are whose."""

    def __init__(self, case, setup):
        mdl, more, mesh = case.mdl, case.more, setup.mesh
        self.case, self.more, self.notes, self.estimates = case, more, [], []
        owner = np.zeros(max(setup.model.region_body) + 1, int)
        for r, b in setup.model.region_body.items():
            owner[r] = b
        regions = np.asarray(mesh.regions or [1] * len(mesh.tets))
        wanted = {frozenset((mdl.names.index(a), mdl.names.index(b))): n
                  for n, (a, b, _, _) in enumerate(more.contacts)}
        cut, came, pairs = (hs.split(mesh, setup.model.region_body,
                                     lambda a, b: wanted.get(frozenset((a, b))))
                            if wanted else (mesh, list(range(len(mesh.nodes))), {}))
        for n, (a, b, _, _) in enumerate(more.contacts):
            if n not in pairs:
                raise NotMeasured(f"contacts[{n}]: {a} and {b} share no face, so there is no joint "
                                  f"between them to resist")
        self.mesh, self.came = cut, came
        nodes = np.array(cut.nodes, float)
        tris = [tuple(t) for t in cut.tris]

        # the triangles each entry stands on, each with the elements either side of it
        def on(refs, what):
            """[(triangle, body of the ref)]"""
            by: dict = {}
            for ref in refs:
                by.setdefault(ref[0], []).append(ref)
            out = [(t, b) for b, mine in by.items() for t in setup.triangles(mine)]
            if not out:
                raise NotMeasured(f"{what} holds no mesh triangle: the mesh is too coarse for it "
                                  f"(give a smaller `mesh_mm`)")
            return out

        fixed_on = [on(refs, "a face held at a temperature") for _, refs, _ in case.fixed]
        heat_on = [None if kind == "body" else on(where, "a heated face")
                   for kind, _, where, _ in case.heat]
        film_on = [on(refs, "a convecting face") for _, refs, _, _ in case.films]
        stream_on = [on(s["refs"], "a stream's face") for s in more.streams]
        glow_on = [on(refs, "a radiating face") for _, refs, _, _ in more.radiation]
        every = {t for rows in (*fixed_on, *film_on, *stream_on, *glow_on,
                                *(h for h in heat_on if h)) for t, _ in rows}
        sides = fem.element_faces(mesh, every)
        opposite = {}                   # a cut triangle's twin, by its first side's nodes
        for a, b in pairs.values():
            for x, y in zip(a.tolist(), b.tolist()):
                opposite[tuple(x)], opposite[tuple(y)] = tuple(y), tuple(x)

        def side(t, body):
            """The triangle's nodes on *body*'s side of a cut joint."""
            tri = tris[t]
            if tri in opposite and owner[regions[sides[t][0][0]]] != body:
                return opposite[tri]
            return tri

        fixed, self.held_by = {}, {}
        clash = False
        for n, rows in enumerate(fixed_on):
            for i in {i for t, b in rows for i in side(t, b)}:
                clash |= i in fixed and fixed[i] != case.fixed[n][2]
                if i not in fixed:
                    fixed[i], self.held_by[i] = case.fixed[n][2], n
        if clash:
            self.notes.append("two faces held at different temperatures meet at an edge: the first "
                              "stated holds there, and the heat across that edge grows with a finer "
                              "mesh without limit, so do not trust the heat flows")
        taken = {}

        def open_to_air(rows, label, claim):
            kept, bonded, twice, still = [], 0, 0, 0
            for t in dict.fromkeys(t for t, _ in rows):
                if len(sides.get(t, ())) != 1:
                    bonded += 1
                elif all(i in fixed for i in tris[t]):
                    still += 1
                elif claim and t in taken:
                    twice += 1
                else:
                    if claim:
                        taken[t] = label
                    kept.append(tris[t])
            if bonded:
                self.notes.append(f"{label}: the part of its faces that touches another body is "
                                  f"not in the open and is left out")
            if still:
                self.notes.append(f"{label}: where its faces are also held at a temperature it is "
                                  f"left out (it cannot change that temperature)")
            if twice:
                self.notes.append(f"{label}: some of its faces are already in an earlier `streams` "
                                  f"or `convection` entry, which is the one used there")
            if not kept:
                raise NotMeasured(f"{label}: none of its faces is left in the open")
            return np.array(kept)

        streams = []
        for n, (s, rows) in enumerate(zip(more.streams, stream_on)):
            capacity = s["fluid"].density * s["flow"][0] / 3600 * s["fluid"].cp
            streams.append(hs.Stream(open_to_air(rows, f"streams[{n}]", True),
                                     s["h"][0] * fem.W_M2_TO_DECK, s["inlet"],
                                     capacity * fem.W_TO_DECK, s["direction"]))
        self.film_rows, films = [], []
        for n, (row, rows) in enumerate(zip(case.films, film_on)):
            films.append(hs.Film(open_to_air(rows, f"convection[{n}]", True),
                                 row[2][0] * fem.W_M2_TO_DECK, row[3]))
        self.air_rows = []
        for value in case.airs:
            got, said = air_load.cool(setup, value, "a `convection` entry")
            for name, at, per_k, held, notes in got:
                open_ = np.array([t not in taken and not all(i in fixed for i in tris[t]) for t in at.tolist()], bool)
                if not open_.all():
                    notes.append(f"{name}: where its skin is held at a temperature or has a `convection` or `streams` entry of "
                                 f"its own, the flow's cooling is left out ({100 * per_k[~open_].sum() / per_k.sum():.0f} % "
                                 f"of it)")
                self.notes += notes
                if not open_.any():
                    continue
                mine = np.array([tris[t] for t in at[open_].tolist()])
                area = hs.face_areas(nodes, mine)[0].sum(1)
                per_k, held = per_k[open_], held[open_]
                self.air_rows.append((name, float(per_k.sum()), float(held.sum())))
                films.append(hs.Film(mine, per_k * fem.W_TO_DECK / area, float(held.sum() / per_k.sum()),
                                     held * fem.W_TO_DECK / area))
            self.notes += said
        glows = [hs.Radiation(open_to_air(rows, f"radiation[{n}]", False), row[2][0], row[3])
                 for n, (row, rows) in enumerate(zip(more.radiation, glow_on))]
        contacts = [hs.Contact(*pairs[n], fem.W_M2_TO_DECK / r)
                    for n, (_, _, r, _) in enumerate(more.contacts)]

        k, table_said = {}, []
        for r, b in setup.model.region_body.items():
            axes, table = case.figures[b]["k_law"]
            k[r] = hs.Conductivity(axes, table)
        k_scale = c_scale = None
        if any(more.infill):
            k_scale, c_scale, words, estimates = _infill(more, mesh, regions, owner, case.figures)
            table_said += words
            self.estimates += estimates
        self.words = table_said

        volume = np.array([fem.tet_volume(tet, cut.nodes) for tet in cut.tets]) if any(
            kind == "body" for kind, *_ in case.heat) else None
        flux, sources, self.heat_rows = [], {}, []
        for (kind, _, where, value), rows in zip(case.heat, heat_on):
            if kind == "body":
                mine = [r for r, b in setup.model.region_body.items() if b == where]
                v = float(volume[np.isin(regions, mine)].sum())
                if not v:
                    raise NotMeasured(f"{mdl.names[where]} has no volume of its own in the mesh "
                                      f"(another body overlaps all of it), so no heat can be made "
                                      f"in it")
                for r in mine:
                    sources[r] = sources.get(r, 0.0) + value * fem.W_TO_DECK / v
                self.heat_rows.append((value, None))
                continue
            chosen = np.array([side(t, b) for t, b in dict(rows).items() if sides.get(t)])
            area = float(hs.face_areas(nodes, chosen)[0].sum())
            q = value * fem.W_TO_DECK / area if kind == "power" else value * fem.W_M2_TO_DECK
            flux.append((chosen, q))
            self.heat_rows.append((q * area / fem.W_TO_DECK, area))
        capacity = {}
        if more.capacity:
            capacity = {r: more.capacity[b][0][0] * 1000 * more.capacity[b][1][0] * 1e-6
                        for r, b in setup.model.region_body.items()}
        known = {came[i] for i in fixed} | {came[i] for f in (*films, *glows, *streams)
                                            for i in np.unique(f.tris).tolist()}
        if not more.transient:
            case._sinks_from(setup, known)
        self.asm = hs.Assembled(hs.Problem(
            nodes, np.array(cut.tets), regions, k, fixed, flux, sources, films, glows, contacts,
            streams, capacity, k_scale, c_scale))

    def rows(self, flows, held):
        """`heat_balance`'s rows of W, from the solver's flows and the held nodes' heat."""
        case, more = self.case, self.more
        through = [0.0] * len(case.fixed)
        for i, w in zip(self.asm.fixed.tolist(), held):
            through[self.held_by[i]] += float(w)
        out = {
            "temperatures": [{"faces": sel, "temp_c": t, "heat_in_w": _r(w, 6)}
                             for (sel, _, t), w in zip(case.fixed, through)],
            "heat": [], "convection": [
                {"faces": row[0], "heat_out_w": _r(-w, 6), "area_mm2": _r(area, 3),
                 "mean_surface_c": _r(mean), "h_w_m2k": row[2][0], "ambient_c": row[3]}
                for row, (w, area, mean) in zip(case.films, flows["films"])] + [
                {"from": "flow", "body": name, "heat_out_w": _r(-w, 6), "area_mm2": _r(area, 3), "mean_surface_c": _r(mean),
                 "w_per_k": _r(per_k, 6), "h_w_m2k": _r(per_k / area * 1e6), "ambient_c": _r(held / per_k)}
                for (name, per_k, held), (w, area, mean) in zip(self.air_rows, flows["films"][len(case.films):])]}
        for (kind, said, _, _), (watts, area) in zip(case.heat, self.heat_rows):
            row = {"body" if kind == "body" else "faces": said, "heat_in_w": _r(watts, 6)}
            if area:
                row.update(area_mm2=_r(area, 3), flux_w_m2=_r(watts / area * 1e6, 3))
            out["heat"].append(row)
        if more.radiation:
            out["radiation"] = [
                {"faces": row[0], "heat_out_w": _r(-w, 6), "area_mm2": _r(area, 3),
                 "mean_surface_c": _r(mean), "emissivity": row[2][0], "ambient_c": row[3]}
                for row, (w, area, mean) in zip(more.radiation, flows["radiation"])]
        if more.streams:
            out["streams"] = [
                {"faces": s["faces"], "heat_out_w": _r(-w, 6), "area_mm2": _r(area, 3),
                 "mean_surface_c": _r(mean), "inlet_c": s["inlet"],
                 "outlet_c": _r(s["inlet"] - w / (s["fluid"].density * s["flow"][0] / 3600
                                                  * s["fluid"].cp), 3),
                 "h_w_m2k": s["h"][0], "flow_m3_h": s["flow"][0]}
                for s, (w, area, mean) in zip(more.streams, flows["streams"])]
        if more.contacts:
            out["contacts"] = [
                {"bodies": [a, b], "r_m2k_w": r, "area_mm2": _r(area, 3),
                 "heat_w": _r(abs(w), 6), "mean_drop_c": _r(abs(drop))}
                for (a, b, r, _), (w, area, drop) in zip(more.contacts, flows["contacts"])]
        return out

    def balance(self, rows, power=1.0):
        parts = ([r["heat_in_w"] for r in rows["temperatures"]]
                 + [power * w for w, _ in self.heat_rows]
                 + [-r["heat_out_w"] for key in ("convection", "radiation", "streams")
                    for r in rows.get(key, ())])
        return sum(w for w in parts if w > 0), -sum(w for w in parts if w < 0)


def _guard(work):
    """The solver's own failures as the answers a caller reads."""
    try:
        return work()
    except hs.TimeUp:
        raise fem.Unavailable("the heat solve passed its time limit: give a larger `mesh_mm`, a "
                              "larger `step_s` or a longer `time_limit_s`") from None
    except hs.DidNotSettle as exc:
        raise fem.Unavailable(f"the heat solve did not settle: {exc}") from None


def solve_steady(case, setup, deadline):
    """(Built, temperatures per node of its mesh, balance pieces, rows, seconds)."""
    built = Built(case, setup)
    got = _guard(lambda: hs.steady(built.asm, deadline=deadline))
    n = built.asm.n
    rows = built.rows(built.asm.flows(got.temps), built.asm.held_flows(got.temps))
    return built, got.temps[:n], built.balance(rows), rows, got.seconds


def solve_transient(case, setup, deadline, step=None, probes=None):
    """The march: (Built, the temperatures at the moment of the peak, balance pieces in J,
    rows at the end, seconds, what `transient` answers)."""
    began = time.monotonic()
    built, tr = Built(case, setup), case.more.transient
    asm, n = built.asm, built.asm.n
    if tr.start == "steady":
        if not (case.fixed or case.films or case.airs or case.more.sinks):
            raise NotMeasured("`start_c` \"steady\" needs something that takes heat away: with "
                              "none there is no steady state to start from; give `start_c` in "
                              "deg C")
        start = _guard(lambda: hs.steady(asm, tr.factors[0], deadline=deadline)).temps
    else:
        start = np.full(asm.size, tr.start)
        at = n
        for s in asm.pb.streams:
            start[at:at + s.stations] = s.inlet
            at += s.stations
    owner = [np.unique(np.asarray(built.mesh.tets)[[
        case.mdl.region_body[r] == b for r in np.asarray(asm.pb.regions).tolist()]])
        for b in range(len(case.mdl.names))]
    times, tops, seen = [], [], []
    best = {"t": 0.0, "top": -np.inf, "temps": None}
    marks = [fem.interpolate_at(built.mesh, p) for p in probes or ()]

    def see(t, temps):
        field_keep.instant(t, temps[:n])
        top = [float(temps[mine].max()) if len(mine) else float("nan") for mine in owner]
        times.append(t)
        tops.append(top)
        seen.append([float(sum(w * temps[i] for i, w in m)) if m else None for m in marks])
        if np.nanmax(top) > best["top"]:
            best.update(t=t, top=float(np.nanmax(top)), temps=temps[:n].copy())

    energy = {"in": 0.0, "out": 0.0}
    mass = asm.mass()
    ones = np.zeros(asm.size)
    ones[:n] = 1.0
    stated_w = sum(w for w, _ in built.heat_rows)

    def count(seconds, factor, temps):
        f = asm.flows(temps)
        parts = [stated_w * factor] + [w for key in ("films", "radiation", "streams")
                                       for w, *_ in f[key]]
        for w in parts:
            energy["in" if w > 0 else "out"] += abs(w) * seconds

    end = _guard(lambda: hs.transient(asm, start, tr.duration, step or tr.step, tr.factor, see,
                                      deadline, count))
    stored = float(ones @ (mass @ (end - start))) / fem.W_TO_DECK
    if len(asm.fixed):
        # what the held faces gave is what closes it: it is not measured apart
        gave = stored - energy["in"] + energy["out"]
        energy["in" if gave > 0 else "out"] += abs(gave)
    rows = built.rows(asm.flows(end), np.zeros(len(asm.fixed)))
    for key in ("temperatures",):
        for row in rows[key]:
            row["heat_in_w"] = None
    names, tops = case.mdl.names, np.array(tops)
    pick = np.unique(np.linspace(0, len(times) - 1, HISTORY).round().astype(int))
    bodies = []
    for b, name in enumerate(names):
        i = int(np.nanargmax(tops[:, b]))
        row = {"body": name, "peak_c": _r(tops[i, b], 3), "peak_at_s": _r(times[i], 4),
               "end_c": _r(tops[-1, b], 3),
               "history": [[_r(times[j], 4), _r(tops[j, b], 3)] for j in pick]}
        if tr.limit is not None:
            over = np.flatnonzero(tops[:, b] > tr.limit)
            row["over_limit_from_s"] = _r(times[over[0]], 4) if len(over) else None
            row["over_limit_s"] = _r(float(sum(times[j] - times[j - 1] for j in over if j)), 4)
        bodies.append(row)
    answer = {"duration_s": tr.duration, "steps": len(times) - 1,
              "step_s": _r(times[1] - times[0], 6), "step_was": tr.step_was,
              "start_c": tr.start, "peak_c": _r(best["top"], 3), "peak_at_s": _r(best["t"], 4),
              "still_rising": bool(best["t"] >= times[-1] - 1e-9 and best["top"] > np.nanmax(tops[0])
                                   + 1e-3),
              "stored_j": _r(stored, 6), "bodies": bodies}
    if tr.limit is not None:
        answer["limit_c"] = tr.limit
    histories = [[[_r(times[j], 4), _r(seen[j][m], 3)] for j in pick] if marks[m] else None
                 for m in range(len(marks))]
    # in less out is what the solid stored
    out = energy["out"] + max(stored, 0.0)
    got = energy["in"] + max(-stored, 0.0)
    return built, best["temps"], (got, out), rows, time.monotonic() - began, answer, histories
