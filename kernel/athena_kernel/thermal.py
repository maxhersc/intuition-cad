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
"""
import shutil
import tempfile
import time
from dataclasses import dataclass, field, replace

from . import fem, kept_results
from . import thermal_inputs as ti
from .model import KernelError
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


class Case:
    """The stated thermal problem on a model, ready to be solved on any mesh of it."""

    def __init__(self, mdl, temperatures, heat, convection, figures, source=None):
        fixed = ti.parse_temperatures(temperatures)
        heat = ti.parse_heat(heat)
        films = ti.parse_convection(convection, source)
        if not fixed and not films:
            raise NotMeasured(ti.NO_STEADY_STATE)
        self.mdl, self.figures = mdl, figures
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
                if short in row:
                    shared = all(r[short] is row[short] or r[short] == row[short]
                                 for r in self.figures)
                    out[key if shared else f"materials[{name}].{key}"] = row[short]
        for n, (_, _, h, _) in enumerate(self.films):
            out[f"convection[{n}].h_w_m2k"] = h
        return out

    def inputs(self):
        return {name: {"value": f[0], "source": f[2]} for name, f in self.named_figures().items()}

    def solve(self, setup, work, deadline):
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
        known = set(heat.fixed) | {i for tris in film_rows for t in tris
                                   for i in setup.mesh.tris[t]}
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
        off = into - out
        big = max(into, out)
        return ({"temperatures": fixed, "heat": heats, "convection": films},
                {"in_w": _r(into, 6), "out_w": _r(out, 6), "in_minus_out_w": _r(off, 6),
                 "off_fraction": _r(abs(off) / big, 6) if big > BALANCE_FLOOR_W else 0.0,
                 "closes": abs(off) <= max(BALANCE_FRACTION * big, BALANCE_FLOOR_W)})

    @staticmethod
    def _face_nodes(mesh, e, f):
        """The six nodes of face *f* of element *e*, corners then middles (01, 12, 20)."""
        tet = mesh.tets[e]
        a, b, c = fem.TET_FACES[f - 1]
        middle = {frozenset(p): tet[4 + k] for k, p in enumerate(
            ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1)))}
        return (tet[a], tet[b], tet[c], middle[frozenset((a, b))], middle[frozenset((b, c))],
                middle[frozenset((c, a))])


def balance_warning(solved):
    b = solved.balance
    if b["closes"]:
        return None
    return (f"the heat in does not equal the heat out ({b['in_w']:.4g} W in, {b['out_w']:.4g} W "
            f"out): the mesh or the setup is not what was meant, do not trust the numbers")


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
            time_limit_s=DEFAULT_SECONDS):
    """Steady temperatures of a body, or of `bodies` bonded to it where they touch.
    `temperatures` [{faces, temp_c}], `heat` [{faces, heat_w | flux_w_m2} or {body,
    heat_w}], `convection` [{faces, h_w_m2k, h_source, ambient_c}], conductivity
    `k_w_mk` in W/(m K) (one body's own in `materials`). See docs/sim/thermal.md."""
    started = time.monotonic()
    said = {"assumptions": list(ti.ASSUMPTIONS)}
    try:
        out = _thermal(started, body, k_w_mk, k_source, temperatures, heat, convection, source,
                       bodies, materials, mesh_mm, converge, probes, time_limit_s)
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


def _thermal(started, body, k_w_mk, k_source, temperatures, heat, convection, source, bodies,
             materials, mesh_mm, converge, probes, time_limit_s):
    mdl, _, _, deadline = common_inputs(body, bodies, None, None, time_limit_s, started)
    figures = ti.body_figures(mdl.names, {"k": (k_w_mk, k_source or source)}, materials,
                              ti.BODY_KEYS)
    case = Case(mdl, temperatures, heat, convection, figures, source)
    h, size_was = mesh_size(mdl, mesh_mm)
    setup, solved = _solve(mdl, h, case, deadline)
    mesh = setup.mesh
    out = {"measured": True, "status": "MEASURED", "body": mdl.names[0],
           **temperatures_answer(mdl, setup, solved),
           "mesh": {"size_mm": _r(h, 4), "size_was": size_was, "nodes": len(mesh.nodes),
                    "elements": len(mesh.tets), "order": 2, "mesher": "gmsh", "solver": "ccx",
                    "mesh_seconds": _r(mesh.seconds, 2), "solve_seconds": _r(solved.seconds, 2)},
           "inputs": case.inputs(), "warnings": list(solved.notes),
           "assumptions": list(ti.ASSUMPTIONS)}
    off = balance_warning(solved)
    if off:
        out["warnings"].insert(0, off)
    if case.films:
        out["assumptions"].append(ti.FILM_ASSUMPTION)
    if mdl.several:
        out["assumptions"].append(ti.BONDED_ASSUMPTION)
        for a, b, v in mdl.overlaps:
            out["warnings"].append(f"{a} and {b} overlap by {v:.4g} mm3: the overlap is meshed "
                                   f"once, as {a}'s material")
    names, said = estimate_words(case.named_figures())
    out["estimates"] = names
    if said:
        out["assumptions"].append(said)
    if probes:
        out["probes"] = [_probe(mesh, solved.temps, *row) for row in probe_nodes(mesh, probes)]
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
        + f", coldest {cold['temp_c']:.2f} C at {cold['at_mm']}; {b['in_w']:.4g} W in, "
        f"{b['out_w']:.4g} W out" + ("" if b["closes"] else " (DOES NOT BALANCE)")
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
        finer, again = _solve(mdl, h2, case, deadline)
    except (fem.Unavailable, NotMeasured) as exc:
        return {"ran": False, "summary": f"mesh not converged: the half-size mesh could not be "
                                         f"solved ({exc})"}
    stated = [t for _, _, t in case.fixed] + [ambient for _, _, _, ambient in case.films]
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
    row["summary"] = (f"convergence ({h:g} to {h2:g} mm): {', '.join(words)}, of a "
                      f"{spread:.4g} C spread")
    return row


# ── temperatures as a load of `stress` ──────────────────────────────────────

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
        self.case = Case(mdl, thermal.get("temperatures"), thermal.get("heat"),
                         thermal.get("convection"), self.figures, source)

    def apply(self, setup, materials, work, deadline):
        """Solve the heat on *setup*'s mesh, load its boundary with the temperatures and
        return (the solved heat, {region: material with its expansion})."""
        solved = self.case.solve(setup, work, deadline)
        setup.boundary.temperatures = solved.temps
        setup.boundary.reference_c = self.reference_c
        return solved, {
            r: replace(materials[r] if isinstance(materials, dict) else materials,
                       expansion=self.figures[b]["expansion"][0])
            for r, b in setup.model.region_body.items()}

    def words(self, out, mdl, setup, solved):
        """Say in `stress`'s answer what the temperatures were and what they rest on."""
        got = temperatures_answer(mdl, setup, solved)
        out["thermal"] = {"reference_c": self.reference_c, **got}
        out["inputs"].update(self.case.inputs())
        out["inputs"]["reference_c"] = {"value": self.reference_c, "source": "stated"}
        out["assumptions"] += [a for a in ti.ASSUMPTIONS] + list(ti.STRESS_ASSUMPTIONS)
        if self.case.films:
            out["assumptions"].append(ti.FILM_ASSUMPTION)
        if mdl.several:
            out["assumptions"].append(ti.BONDED_ASSUMPTION)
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
        names, said = estimate_words(self.case.named_figures())
        if names:
            out["estimates"] += names
            out["assumptions"].append(said)
        out["summary"] += (f"; with temperatures {got['min_temp_c']:.2f} to "
                           f"{got['max_temp_c']:.2f} C, free of stress at {self.reference_c:g} C"
                           + (f"; the caller's own estimate also of {', '.join(names)}"
                              if names else ""))
