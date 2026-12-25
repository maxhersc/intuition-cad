"""`thermal`: steady heat conduction in one body, or in several bodies bonded where
they touch, by finite elements (docs/sim/thermal.md).

    thermal(body, k_w_mk, k_source, temperatures=, heat=, convection=, ...)

A `mechanics.QUERIES` entry like `stress`, on the same model, face selectors, mesh and
programs (`stress._Model`, `stress.Setup`, `fem.py`): `gmsh` meshes a copy of the solid
in a temporary folder that is removed, `ccx` solves `*HEAT TRANSFER, STEADY STATE`. It
READS AND NEVER WRITES.

THERMAL STRESS IS `stress` WITH A `thermal` ARGUMENT, not an option here. The figures a
person judges there (the peak and whether it sits at a constraint, the peak away from
them, the safety factor, the reactions, the convergence) are all `stress`'s, as are its
supports, its mechanical loads and its acceptance kinds: `Case` solves the temperatures
on `stress`'s own mesh and hands them over, and nothing about reading a stress is
written twice.

THE HEAT BALANCE IS A CHECK, not a restatement: the heat through a face held at a
temperature is read from the solver's nodal flows, the convection is integrated from the
solved temperatures, and the stated heat is the caller's; what does not add up is said.

PAST THE PLAIN STEADY PROBLEM (contact resistance, radiation, air that warms, conductivity
by direction, temperature or infill, time) the same mesh and faces go to this kernel's own
solver: `thermal_more.py`, `heat_solver.py` (docs/sim/cooling.md).
"""
import shutil
import tempfile
import time
from dataclasses import dataclass, field, replace

from . import fem, kept_results
from . import thermal_inputs as ti
from .model import KernelError
from .thermal_more import More
from .thermal_more_inputs import BODY_MORE
from .stress import (
    Setup, _face_words, _pt, _r, common_inputs, mesh_size, probe_nodes)
from .stress_inputs import (
    CONVERGED_FRACTION, DEFAULT_SECONDS, MAX_ELEMENTS, NotMeasured, estimate, estimate_words,
    not_measured)

#: The heat balance is said not to close when it is off by more than this fraction.
BALANCE_FRACTION = 0.01
#: ...and by more than this many watts (a solid at one temperature carries only round-off).
BALANCE_FLOOR_W = 1e-6
#: A thermal strain past this is outside small-displacement theory, and most likely an
#: expansion coefficient given in um/(m K).
LARGE_STRAIN = 0.05


@dataclass
class Solved:
    """The temperatures on a mesh (deg C per node) and where the heat went (W)."""
    temps: list
    rows: dict
    balance: dict
    seconds: float
    notes: list = field(default_factory=list)
    solver: str = "ccx"
    more: dict = field(default_factory=dict)        # what only `thermal_more.py` answers


class Case:
    """The stated thermal problem on a model, ready to be solved on any mesh of it."""

    def __init__(self, mdl, temperatures, heat, convection, figures, source=None, more=None):
        fixed = ti.parse_temperatures(temperatures)
        heat = ti.parse_heat(heat)
        self.airs, convection = ti.split_air(convection)
        films = ti.parse_convection(convection, source)
        self.more = more or More(mdl)
        if not fixed and not films and not self.airs and not self.more.sinks and not self.more.transient:
            raise NotMeasured(ti.NO_STEADY_STATE)
        self.mdl, self.figures = mdl, figures
        #: whether the plain steady problem CalculiX is given is all of it
        self.plain = not self.more.any and not self.airs and all(
            table is None and len(set(axes)) == 1 for axes, table in (f["k_law"] for f in figures))
        self.probes, self.step_scale = None, 1.0
        self.fixed = [(sel, mdl.faces(sel, "a temperature's `faces`"), t) for sel, t in fixed]
        self.films = [(sel, mdl.faces(sel, "a convection's `faces`"), h, ambient)
                      for sel, h, ambient in films]
        self.heat = []
        for kind, where, value in heat:
            if kind == "body":
                if where not in mdl.names:
                    raise NotMeasured(f"`heat` names the body {where!r}, which is not one of the "
                                      f"analysed bodies {mdl.names}")
                self.heat.append((kind, where, mdl.names.index(where), value))
            else:
                self.heat.append((kind, where, mdl.faces(where, "a heat's `faces`"), value))

    def named_figures(self):
        """{name: (number, tag, text)} of every figure that carries a source."""
        out = {}
        for name, row in zip(self.mdl.names, self.figures):
            for short, key in (("k", "k_w_mk"), ("expansion", "expansion_per_k")):
                if short == "k":
                    alone = all(r["k_figures"].values() is row["k_figures"].values()
                                or list(r["k_figures"].values()) == list(row["k_figures"].values())
                                for r in self.figures)
                    for label, figure in row["k_figures"].items():
                        tail = label.rsplit("k_w_mk", 1)[1]
                        out[("k_w_mk" if alone else f"materials[{name}].k_w_mk") + tail] = figure
                elif short in row:
                    shared = all(r[short] is row[short] or r[short] == row[short]
                                 for r in self.figures)
                    out[key if shared else f"materials[{name}].{key}"] = row[short]
        for n, (_, _, h, _) in enumerate(self.films):
            out[f"convection[{n}].h_w_m2k"] = h
        out.update(self.more.figures())
        return out

    def inputs(self):
        return {name: {"value": f[0], "source": f[2]} for name, f in self.named_figures().items()}

    def solve(self, setup, work, deadline):
        return (self._solve_ccx if self.plain else self._solve_own)(setup, work, deadline)

    def _solve_own(self, setup, work, deadline):
        from . import thermal_more as tmore
        extra = {}
        if self.more.transient:
            built, temps, (got, out), rows, seconds, extra["transient"], extra["histories"] = \
                tmore.solve_transient(self, setup, deadline,
                                      self.more.transient.step * self.step_scale, self.probes)
            unit = "j"
            built.notes += self.more.transient.warnings()
        else:
            built, temps, (got, out), rows, seconds = tmore.solve_steady(self, setup, deadline)
            unit = "w"
        extra.update(words=built.words, estimates=built.estimates)
        setup.mesh = built.mesh             # cut along the joints that resist, if any do
        setup.came = built.came
        return Solved(temps.tolist(), rows, _closes(got, out, unit), seconds, built.notes,
                      "own", extra)

    def _solve_ccx(self, setup, work, deadline):
        mesh, notes = setup.mesh, []
        heat = fem.Heat()
        owner: dict = {}
        clash = False
        for n, (_, refs, temp) in enumerate(self.fixed):
            nodes = {i for t in self._tris(setup, refs, "a face held at a temperature")
                     for i in mesh.tris[t]}
            for i in nodes:
                clash = clash or (i in owner and heat.fixed[i] != temp)
                if i not in owner:
                    owner[i], heat.fixed[i] = n, temp
        if clash:
            notes.append("two faces held at different temperatures meet at an edge: the first "
                         "stated holds there, and the heat flowing across that edge grows with "
                         "a finer mesh without limit, so do not trust the heat flows")
        # which element, and which of its faces, each heated or cooled triangle is
        heated = [None if kind == "body" else self._tris(setup, where, "a heated face")
                  for kind, _, where, _ in self.heat]
        cooled = [self._tris(setup, refs, "a convecting face") for _, refs, _, _ in self.films]
        sides = fem.element_faces(mesh, {t for tris in heated + cooled for t in tris or ()})
        sides = {t: s for t, s in sides.items() if s}
        film_rows, taken = [], {}
        for n, tris in enumerate(cooled):
            _, _, h, ambient = self.films[n]
            kept, bonded, held, twice = [], 0, 0, 0
            for t in tris:
                if len(sides.get(t, ())) != 1:
                    bonded += 1
                elif all(i in heat.fixed for i in mesh.tris[t]):
                    held += 1
                elif t in taken:
                    twice += 1
                else:
                    taken[t] = n
                    kept.append(t)
            if bonded:
                notes.append(f"convection[{n}]: the part of its faces bonded to another body is "
                             f"not in the air and takes no convection")
            if held:
                notes.append(f"convection[{n}]: where its faces are also held at a temperature "
                             f"the convection is left out (it cannot change that temperature); "
                             f"the heat it would carry is not in the balance")
            if twice:
                notes.append(f"convection[{n}]: some of its faces are already in an earlier "
                             f"`convection` entry, which is the one used there")
            heat.film += [(*sides[t][0], h[0] * fem.W_M2_TO_DECK, ambient) for t in kept]
            film_rows.append(kept)
        flux_rows = []
        volumes: dict = {}
        for (kind, _, where, value), tris in zip(self.heat, heated):
            if kind == "body":
                regions = {r for r, b in setup.model.region_body.items() if b == where}
                if where not in volumes:
                    volumes[where] = sum(fem.tet_volume(tet, mesh.nodes)
                                         for tet, r in zip(mesh.tets, mesh.regions) if r in regions)
                if not volumes[where]:
                    raise NotMeasured(f"{self.mdl.names[where]} has no volume of its own in the "
                                      f"mesh (another body overlaps all of it), so no heat can be "
                                      f"made in it")
                q = value * fem.W_TO_DECK / volumes[where]
                for r in regions:
                    heat.sources[r] = heat.sources.get(r, 0.0) + q
                flux_rows.append((value, None))
                continue
            tris = [t for t in tris if t in sides]
            area = sum(fem.tri_area(mesh.tris[t], mesh.nodes) for t in tris)
            q = (value * fem.W_TO_DECK / area if kind == "power" else value * fem.W_M2_TO_DECK)
            # a face between two bonded bodies takes its heat once, through either side
            heat.flux += [(*sides[t][0], q) for t in tris]
            flux_rows.append((q * area / fem.W_TO_DECK, area))
        self._sinks(setup, heat, film_rows)
        k = {r: self.figures[b]["k"][0] * fem.W_MK_TO_DECK
             for r, b in setup.model.region_body.items()}
        temps, flows, seconds = fem.solve_heat(mesh, heat, k, work,
                                               max(2.0, deadline - time.monotonic()))
        rows, balance = self._balance(setup, heat, temps, flows, owner, film_rows, flux_rows, sides)
        return Solved(temps, rows, balance, seconds, notes)

    def _tris(self, setup, refs, what):
        tris = setup.triangles(refs)
        if not tris:
            raise NotMeasured(f"{what} holds no mesh triangle: the mesh is too coarse for it "
                              f"(give a smaller `mesh_mm`)")
        return tris

    def _sinks(self, setup, heat, film_rows):
        """NotMeasured for a piece of the mesh whose temperature nothing decides."""
        self._sinks_from(setup, set(heat.fixed) | {i for tris in film_rows for t in tris
                                                   for i in setup.mesh.tris[t]})

    def _sinks_from(self, setup, known):
        if not known:
            raise NotMeasured(ti.NO_STEADY_STATE)
        for members, sunk in setup.pieces_with(known):
            if not sunk:
                names = sorted({self.mdl.names[self.mdl.region_body[r]] for r in members})
                raise NotMeasured(
                    f"{', '.join(names)} touches nothing that fixes its temperature: it shares no "
                    f"face with the rest and has no `temperatures` or `convection` of its own, so "
                    f"it has no steady state (bodies are bonded only where they touch)")

    def _balance(self, setup, heat, temps, flows, owner, film_rows, flux_rows, sides):
        """Where the heat goes, in W, positive INTO the solid.

        CalculiX's RFL at a node is the whole heat put in there: what holding its
        temperature takes AND the node's share of any flux, film or source on the
        elements around it (measured: on nodes that are not held it is exactly that
        share). So the shares are summed at the held nodes with the solver's own
        integration points and taken off."""
        mesh = setup.mesh
        share = dict.fromkeys(owner, 0.0)

        def spread(ids, weights, q):
            for i, w in zip(ids, weights):
                if i in share:
                    share[i] += w * q

        films = []
        for (sel, _, h, ambient), tris in zip(self.films, film_rows):
            out = area = warm = 0.0
            for t in tris:
                ids = mesh.tris[t]
                for shapes, a in fem.tri_weights(ids, mesh.nodes):
                    temp = sum(w * temps[i] for w, i in zip(shapes, ids))
                    q = h[0] * fem.W_M2_TO_DECK * (temp - ambient) * a
                    spread(ids, shapes, -q)
                    out, area, warm = out + q, area + a, warm + temp * a
            films.append({"faces": sel, "heat_out_w": _r(out / fem.W_TO_DECK, 6),
                          "area_mm2": _r(area, 3),
                          "mean_surface_c": _r(warm / area) if area else None,
                          "h_w_m2k": h[0], "ambient_c": ambient})
        if owner:
            for e, f, q in heat.flux:
                ids = self._face_nodes(mesh, e, f)
                if any(i in share for i in ids):
                    for shapes, a in fem.tri_weights(ids, mesh.nodes):
                        spread(ids, shapes, q * a)
            if heat.sources:
                for tet, r in zip(mesh.tets, mesh.regions):
                    if r in heat.sources and any(i in share for i in tet):
                        for shapes, v in fem.tet_weights(tet, mesh.nodes):
                            spread(tet, shapes, heat.sources[r] * v)
        through = [0.0] * len(self.fixed)
        for i, n in owner.items():
            through[n] += flows[i] - share[i]
        fixed = [{"faces": sel, "temp_c": temp, "heat_in_w": _r(w / fem.W_TO_DECK, 6)}
                 for (sel, _, temp), w in zip(self.fixed, through)]
        heats = []
        for (kind, said, _, _), (watts, area) in zip(self.heat, flux_rows):
            row = {"body" if kind == "body" else "faces": said, "heat_in_w": _r(watts, 6)}
            if area:
                row["area_mm2"] = _r(area, 3)
                row["flux_w_m2"] = _r(watts / area * 1e6, 3)
            heats.append(row)
        flow = ([w / fem.W_TO_DECK for w in through] + [w for w, _ in flux_rows]
                + [-r["heat_out_w"] for r in films])
        into, out = sum(w for w in flow if w > 0), -sum(w for w in flow if w < 0)
        return {"temperatures": fixed, "heat": heats, "convection": films}, _closes(into, out)

    @staticmethod
    def _face_nodes(mesh, e, f):
        """The six nodes of face *f* of element *e*, corners then middles (01, 12, 20)."""
        tet = mesh.tets[e]
        a, b, c = fem.TET_FACES[f - 1]
        middle = {frozenset(p): tet[4 + k] for k, p in enumerate(
            ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1)))}
        return (tet[a], tet[b], tet[c], middle[frozenset((a, b))], middle[frozenset((b, c))],
                middle[frozenset((c, a))])


def _closes(into, out, unit="w"):
    """The heat balance as figures: W, or J over a time."""
    off, big = into - out, max(into, out)
    return {f"in_{unit}": _r(into, 6), f"out_{unit}": _r(out, 6), f"in_minus_out_{unit}": _r(off, 6),
            "off_fraction": _r(abs(off) / big, 6) if big > BALANCE_FLOOR_W else 0.0,
            "closes": bool(abs(off) <= max(BALANCE_FRACTION * big, BALANCE_FLOOR_W))}


def _in_out(b):
    if "in_j" in b:
        return f"{b['in_j']:.4g} J in, {b['out_j']:.4g} J out or stored"
    return f"{b['in_w']:.4g} W in, {b['out_w']:.4g} W out"


def balance_warning(solved):
    b = solved.balance
    if b["closes"]:
        return None
    return (f"the heat in does not equal the heat out ({_in_out(b)}): the mesh or the setup is not what was meant, do not trust the numbers")


def _spot(mdl, mesh, surface, temps, node):
    out = {"temp_c": _r(temps[node], 3), "at_mm": _pt(mesh.nodes[node]),
           "face": _face_words(mdl, mesh.nodes[node]) if node in surface else None}
    if node not in surface:
        out["inside"] = True
    return out


def temperatures_answer(mdl, setup, solved):
    """The hottest and coldest points (and each body's, when several are bonded) and
    where the heat goes: shared by `thermal` and a `stress` with temperatures."""
    mesh, temps = setup.mesh, solved.temps
    surface = {i for tri in mesh.tris for i in tri}
    hot = max(range(len(temps)), key=temps.__getitem__)
    cold = min(range(len(temps)), key=temps.__getitem__)
    out = {"hottest": _spot(mdl, mesh, surface, temps, hot),
           "coldest": _spot(mdl, mesh, surface, temps, cold),
           "heat_balance": {**solved.balance, **solved.rows}}
    out["max_temp_c"], out["min_temp_c"] = out["hottest"]["temp_c"], out["coldest"]["temp_c"]
    if mdl.several:
        per: dict = {}
        for tet, r in zip(mesh.tets, mesh.regions):
            per.setdefault(mdl.region_body[r], set()).update(tet)
        out["bodies"] = []
        for b, name in enumerate(mdl.names):
            row = {"body": name, "meshed": b in per}
            if b in per:
                top = max(per[b], key=temps.__getitem__)
                row.update(max_temp_c=_r(temps[top], 3), at_mm=_pt(mesh.nodes[top]),
                           min_temp_c=_r(min(temps[i] for i in per[b]), 3))
            out["bodies"].append(row)
    return out


# ── the query ───────────────────────────────────────────────────────────────

def thermal(body, k_w_mk=None, k_source=None, temperatures=None, heat=None, convection=None,
            source=None, bodies=None, materials=None, mesh_mm=None, converge=False, probes=None,
            time_limit_s=DEFAULT_SECONDS, radiation=None, contacts=None, streams=None,
            transient=None, infill=None, density_g_cm3=None, density_source=None, cp_j_kgk=None,
            cp_source=None):
    """Steady temperatures of a body, or of `bodies` bonded to it where they touch.
    `temperatures` [{faces, temp_c}], `heat` [{faces, heat_w | flux_w_m2} or {body,
    heat_w}], `convection` [{faces, h_w_m2k, h_source, ambient_c}], conductivity
    `k_w_mk` in W/(m K) (one body's own in `materials`). See docs/sim/thermal.md; and for
    `radiation`, `contacts`, `streams`, `transient`, `infill` and a `k_w_mk` by direction or
    temperature, docs/sim/cooling.md."""
    started = time.monotonic()
    said = {"assumptions": list(ti.ASSUMPTIONS)}
    more = {"radiation": radiation, "contacts": contacts, "streams": streams,
            "transient": transient, "infill": infill, "density": (density_g_cm3, density_source),
            "cp": (cp_j_kgk, cp_source)}
    try:
        out = _thermal(started, body, k_w_mk, k_source, temperatures, heat, convection, source,
                       bodies, materials, mesh_mm, converge, probes, time_limit_s, more)
    except NotMeasured as exc:
        return not_measured(exc.args[0] if exc.args else "the setup cannot be solved", **said)
    except fem.Unavailable as exc:
        return not_measured(str(exc), solver_failed=True, **said)
    except (KernelError, ValueError) as exc:
        return not_measured(str(exc), **said)
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out


def _probe(mesh, temps, label, p, node, d):
    """The temperature at a point: inside the element holding it, else (a point just off
    a curved face, or outside the solid) at the nearest node, saying how far that is."""
    at = fem.interpolate(mesh, temps, p)
    row = {"label": label, "point_mm": _pt(p),
           "temp_c": _r(temps[node] if at is None else at, 4), "in_the_solid": at is not None}
    if at is None:
        row.update(reads_the_nearest_node=True, node_mm=_pt(mesh.nodes[node]),
                   node_distance_mm=_r(d, 4))
    return row


def _solve(mdl, h, case, deadline):
    work = tempfile.mkdtemp(prefix="athena-fem-")
    try:
        setup = Setup(mdl, h, [], [], [], False, None, work, deadline, need_support=False)
        return setup, case.solve(setup, work, deadline)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _said(case):
    """The plain problem's assumptions less those what was stated has lifted."""
    lifted = {0: case.more.transient, 2: case.more.radiation,
              3: any(f["k_law"][1] or len(set(f["k_law"][0])) > 1 for f in case.figures)
              or any(case.more.infill)}
    out = [a for n, a in enumerate(ti.ASSUMPTIONS) if not lifted.get(n)]
    if case.films:
        out.append(ti.FILM_ASSUMPTION)
    if case.airs:
        out.append(ti.AIR_ASSUMPTION)
    if case.mdl.several:
        resist = [f"{a} and {b}" for a, b, _, _ in case.more.contacts]
        out.append(ti.BONDED_ASSUMPTION if not resist else
                   f"every joint but {', '.join(resist)} is BONDED, with no contact resistance")
    return out + case.more.assumptions()


def _thermal(started, body, k_w_mk, k_source, temperatures, heat, convection, source, bodies,
             materials, mesh_mm, converge, probes, time_limit_s, more):
    mdl, _, _, deadline = common_inputs(body, bodies, None, None, time_limit_s, started)
    figures = ti.body_figures(mdl.names, {"k": (k_w_mk, k_source or source)}, materials,
                              ti.BODY_KEYS + BODY_MORE)
    case = Case(mdl, temperatures, heat, convection, figures, source,
                More(mdl, materials=materials, source=source, **more))
    if case.more.transient and probes:
        case.probes = [p for _, p, _, _ in probe_nodes(fem.Mesh([(0.0, 0.0, 0.0)], [], []), probes)]
    h, size_was = mesh_size(mdl, mesh_mm)
    setup, solved = _solve(mdl, h, case, deadline)
    mesh = setup.mesh
    out = {"measured": True, "status": "MEASURED", "body": mdl.names[0],
           **temperatures_answer(mdl, setup, solved),
           "mesh": {"size_mm": _r(h, 4), "size_was": size_was, "nodes": len(mesh.nodes),
                    "elements": len(mesh.tets), "order": 2, "mesher": "gmsh",
                    "solver": solved.solver, "mesh_seconds": _r(mesh.seconds, 2), "solve_seconds": _r(solved.seconds, 2)},
           "inputs": case.inputs(), "warnings": list(solved.notes),
           "assumptions": _said(case) + solved.more.get("words", [])}
    march = solved.more.get("transient")
    if march:
        out["transient"] = march
        if march["still_rising"]:
            out["warnings"].insert(0, f"still rising at {march['duration_s']:g} s: the peak is only "
                                      f"the hottest so far, give a longer `duration_s`")
    off = balance_warning(solved)
    if off:
        out["warnings"].insert(0, off)
    if mdl.several:
        for a, b, v in mdl.overlaps:
            out["warnings"].append(f"{a} and {b} overlap by {v:.4g} mm3: the overlap is meshed "
                                   f"once, as {a}'s material")
    names, said = estimate_words(case.named_figures())
    names += solved.more.get("estimates", [])
    out["estimates"] = names
    if said:
        out["assumptions"].append(said)
    if probes:
        out["probes"] = [_probe(mesh, solved.temps, *row) for row in probe_nodes(mesh, probes)]
        for row, history in zip(out["probes"], solved.more.get("histories") or ()):
            row["history"] = history
    if converge:
        out["convergence"] = _converge(mdl, h, case, setup, solved, deadline)
        out["warnings"].append(out["convergence"]["summary"])
    else:
        out["warnings"].append("mesh not converged unless `converge` ran: run with converge=true "
                               "to see how far the temperatures move on a finer mesh")
    kept_results.keep("heat", mdl.names, nodes=mesh.nodes, tris=mesh.tris,
                      surfaces=mesh.surfaces, u=None, values=solved.temps)
    hot, cold, b = out["hottest"], out["coldest"], solved.balance
    out["summary"] = (
        f"hottest {hot['temp_c']:.2f} C at {hot['at_mm']}"
        + (f" in {hot['face']['body']}" if hot["face"] and "body" in hot["face"] else "")
        + (f" after {march['peak_at_s']:g} of {march['duration_s']:g} s" if march else "")
        + f", coldest {cold['temp_c']:.2f} C at {cold['at_mm']}; {_in_out(b)}" + ("" if b["closes"] else " (DOES NOT BALANCE)")
        + f"; {len(mesh.tets)} tetrahedra of {h:g} mm"
        + (f"; resting on the caller's own estimate of {', '.join(names)}" if names else ""))
    return out


def _converge(mdl, h, case, setup, solved, deadline):
    """Solve again at half the size and say how far the hottest and coldest moved, as a
    fraction of the spread of temperatures in the problem (a fraction of a figure in deg
    C would depend on where its zero lies)."""
    h2 = h / 2.0
    if estimate(mdl.volume, h2) > MAX_ELEMENTS:
        return {"ran": False, "summary": f"mesh not converged: the half-size mesh ({h2:g} mm) "
                                         f"would be too large to solve in time, so it was not run"}
    try:
        case.step_scale = 0.5
        finer, again = _solve(mdl, h2, case, deadline)
    except (fem.Unavailable, NotMeasured) as exc:
        return {"ran": False, "summary": f"mesh not converged: the half-size mesh could not be "
                                         f"solved ({exc})"}
    finally:
        case.step_scale = 1.0
    stated = [t for _, _, t in case.fixed] + [ambient for _, _, _, ambient in case.films] \
        + [r[3] for r in case.more.radiation] + [s["inlet"] for s in case.more.streams]
    ends = [*stated, max(solved.temps), min(solved.temps)]
    spread = max(ends) - min(ends)
    row = {"ran": True, "mesh_mm": [_r(h, 4), _r(h2, 4)],
           "elements": [len(setup.mesh.tets), len(finer.mesh.tets)], "spread_c": _r(spread)}
    words = []
    row["converged"] = True
    for name, pick in (("max_temp", max), ("min_temp", min)):
        a, b = pick(solved.temps), pick(again.temps)
        change = (b - a) / spread if spread > 1e-6 else 0.0
        row[f"{name}_c"], row[f"{name}_change"] = [_r(a, 3), _r(b, 3)], _r(change, 6)
        row["converged"] = row["converged"] and abs(change) < CONVERGED_FRACTION
        words.append(f"{'hottest' if pick is max else 'coldest'} {b - a:+.3g} C")
    also = " and half the time step" if case.more.transient else ""
    row["summary"] = (f"convergence ({h:g} to {h2:g} mm{also}): {', '.join(words)}, of a "
                      f"{spread:.4g} C spread")
    return row


# ── temperatures as a load of `stress` ──────────────────────────────────────

def _between(x, rows):
    """The table's value at *x*: straight between rows, level outside them."""
    if x <= rows[0][0]:
        return rows[0][1]
    for (a, u), (b, v) in zip(rows, rows[1:]):
        if x <= b:
            return u + (v - u) * (x - a) / (b - a)
    return rows[-1][1]


class StressCase:
    """`stress`'s `thermal` argument: the heat problem, each body's expansion and the
    temperature the solid is free of stress at."""

    def __init__(self, mdl, thermal, source=None):
        ti.check_stress_keys(thermal)
        source = thermal.get("source") or source
        self.reference_c = ti.reference(thermal.get("reference_c"))
        self.figures = ti.body_figures(
            mdl.names, {"k": (thermal.get("k_w_mk"), thermal.get("k_source") or source),
                        "expansion": (thermal.get("expansion_per_k"),
                                      thermal.get("expansion_source") or source)},
            thermal.get("materials"), ti.BODY_STRESS_KEYS)
        self.softening, self.soft_figures = ti.softening(mdl.names, thermal, thermal.get("materials"),
                                                         source)
        self.field = thermal.get("field")
        if self.field is not None:
            # another solve's temperatures (`coupled`'s heat at one instant), read onto this mesh
            if not isinstance(self.field, dict) or set(self.field) != {"nodes", "tets", "temps"}:
                raise NotMeasured("`thermal.field` is \"=heat.field\" in a run of `coupled`: the "
                                  "temperatures of its heat at that instant")
            if any(thermal.get(k) for k in ("temperatures", "heat", "convection", "radiation", "streams")):
                raise NotMeasured("`thermal.field` is the temperatures themselves: leave out "
                                  "`temperatures`, `heat`, `convection`, `radiation` and `streams`")
            self.case = None
            return
        self.case = Case(mdl, thermal.get("temperatures"), thermal.get("heat"),
                         thermal.get("convection"), self.figures, source,
                         More(mdl, radiation=thermal.get("radiation"), contacts=thermal.get("contacts"),
                              streams=thermal.get("streams"), source=source))

    def apply(self, setup, materials, work, deadline):
        """Solve the heat on *setup*'s mesh, load its boundary with the temperatures and
        return (the solved heat, {region: material with its expansion})."""
        whole = len(setup.mesh.nodes)
        solved = self._read(setup) if self.case is None else self.case.solve(setup, work, deadline)
        if len(setup.mesh.nodes) > whole:
            # a joint that resists has a temperature on each side: its nodes are double, and the
            # two copies move as one (the bodies stay bonded), held wherever the first is
            glued = setup.boundary.glued = {i: setup.came[i] for i in range(whole, len(setup.mesh.nodes))}
            setup.fixed_nodes |= {i for i, n in glued.items() if n in setup.fixed_nodes}
            setup.held_nodes.update({i: setup.held_nodes[n] for i, n in glued.items() if n in setup.held_nodes})
        setup.boundary.temperatures = solved.temps
        setup.boundary.reference_c = self.reference_c
        return solved, {
            r: replace(materials[r] if isinstance(materials, dict) else materials,
                       expansion=self.figures[b]["expansion"][0],
                       softening=[row[:2] for row in self.softening[b]] if b in self.softening else None)
            for r, b in setup.model.region_body.items()}

    def _read(self, setup):
        from .heat_march import onto
        f = self.field
        temps, outside = onto(f["nodes"], f["tets"], f["temps"], setup.mesh.nodes)
        far = outside / len(temps)
        if far > 0.2:
            raise NotMeasured(f"{100 * far:.0f} % of the stressed body lies outside the bodies whose "
                              f"temperatures were followed: name the same bodies in `heat`")
        notes = [f"{outside} of {len(temps)} nodes lie just outside the mesh the temperatures were solved "
                 f"on and take its nearest node's"] if far > 0.02 else []
        return Solved(temps.tolist(), {}, {"closes": True}, 0.0, notes, "coupled")

    def yield_shares(self, setup):
        """Each node's share of the stated yield stress at its own temperature (None when
        nothing softens); where bodies meet, the weaker one's."""
        if not self.softening:
            return None
        temps, out = setup.heat.temps, [None] * len(setup.mesh.nodes)
        for e, tet in enumerate(setup.mesh.tets):
            table = self.softening.get(setup.model.region_body[setup.mesh.regions[e]])
            for n in tet:
                share = 1.0 if table is None else _between(temps[n], [(r[0], r[2]) for r in table])
                out[n] = share if out[n] is None else min(out[n], share)
        return [1.0 if v is None else v for v in out]

    def words(self, out, mdl, setup, solved):
        """Say in `stress`'s answer what the temperatures were and what they rest on."""
        got = temperatures_answer(mdl, setup, solved)
        out["thermal"] = {"reference_c": self.reference_c, **got}
        figures = {} if self.case is None else self.case.named_figures()
        out["inputs"].update({} if self.case is None else self.case.inputs())
        out["inputs"]["reference_c"] = {"value": self.reference_c, "source": "stated"}
        out["assumptions"] += (["the temperatures are another solve's at one instant (`coupled`), read "
                                "onto this mesh"] if self.case is None else _said(self.case)) + list(ti.STRESS_ASSUMPTIONS) + [
            ti.SOFT_ASSUMPTION if self.softening else ti.HARD_ASSUMPTION]
        if self.case is not None and self.case.more.contacts:
            out["assumptions"].append(ti.JOINT_ASSUMPTION)
        out["inputs"].update({k: {"value": v[0], "source": v[2]} for k, v in self.soft_figures.items()})
        out["warnings"] += solved.notes
        off = balance_warning(solved)
        if off:
            out["warnings"].insert(0, off)
        far = max(abs(got["max_temp_c"] - self.reference_c),
                  abs(got["min_temp_c"] - self.reference_c))
        strain = max(row["expansion"][0] for row in self.figures) * far
        if strain > LARGE_STRAIN:
            out["warnings"].insert(0, (
                f"the thermal strain reaches {100 * strain:.3g} %, past what this "
                f"small-displacement analysis describes: is `expansion_per_k` in 1/K (12 "
                f"um/(m K) is 12e-6)?"))
        names, said = estimate_words({**figures, **self.soft_figures})
        if names:
            out["estimates"] += names
            out["assumptions"].append(said)
        out["summary"] += (f"; with temperatures {got['min_temp_c']:.2f} to "
                           f"{got['max_temp_c']:.2f} C, free of stress at {self.reference_c:g} C"
                           + (f"; the caller's own estimate also of {', '.join(names)}"
                              if names else ""))
