"""`simulate("coupled")`'s own heat: the design's bodies meshed once, their temperatures marched
with watts, films and air that the other simulations set at every step (docs/sim/coupled.md).
READS AND NEVER WRITES."""
from __future__ import annotations

import math
import shutil
import tempfile
import time

import numpy as np

from . import coupled_expr as ce
from . import fem
from . import heat_solver as hs
from . import thermal_inputs as ti
from .heat_march import March
from .stress import Setup, common_inputs, mesh_size
from .stress_inputs import NotMeasured, stated
from .thermal import BODY_MORE, Case
from .thermal_more import Built, More

FIELDS = ("bodies", "materials", "k_w_mk", "k_source", "density_g_cm3", "density_source", "cp_j_kgk",
          "cp_source", "source", "heat", "convection", "air", "radiation", "contacts", "temperatures",
          "infill", "start_c", "mesh_mm")
STATS = ("max", "mean", "min", "spread")


class Heat:
    def __init__(self, spec, duration, deadline):
        if not isinstance(spec, dict):
            raise NotMeasured(f"`heat` is {{{', '.join(FIELDS)}}}")
        stray = sorted(set(spec) - set(FIELDS))
        if stray:
            raise NotMeasured(f"`heat` has no field {stray[0]!r}; its fields are {', '.join(FIELDS)}")
        names = spec.get("bodies")
        names = [names] if isinstance(names, str) else list(names or [])
        if not names:
            raise NotMeasured("`heat.bodies` names the bodies whose temperatures are followed")
        source = spec.get("source")
        mdl, _, _, _ = common_inputs(names[0], names[1:] or None, None, None,
                                     max(1.0, deadline - time.monotonic()), time.monotonic())
        self.mdl, self.names = mdl, list(mdl.names)
        figures = ti.body_figures(mdl.names, {"k": (spec.get("k_w_mk"), spec.get("k_source") or source)},
                                  spec.get("materials"), ti.BODY_KEYS + BODY_MORE)
        self.figures = {}

        # each driven number: a formula, and 1 in its place in the problem that is meshed
        heat, films, self.watts, self.films = [], [], [], []
        for n, row in enumerate(ti._entries(spec.get("heat"), "heat.heat", ("body", "faces", "heat_w"))):
            if row.get("heat_w") is None:
                raise NotMeasured(f"heat.heat[{n}] needs `heat_w`, W: a number or a formula")
            self.watts.append(ce.number_or_formula(row["heat_w"], f"heat.heat[{n}].heat_w"))
            heat.append({**row, "heat_w": 1.0})
        self.said = [row.get("body") or row.get("faces") for row in heat]
        for n, row in enumerate(ti._entries(spec.get("convection"), "heat.convection",
                                            ("faces", "h_w_m2k", "h_source", "ambient_c"))):
            label = f"heat.convection[{n}]"
            if row.get("h_w_m2k") is None or row.get("ambient_c") is None:
                raise NotMeasured(f"{label} needs `h_w_m2k` and `ambient_c`: numbers or formulas")
            if not ce.is_formula(row["h_w_m2k"]):
                self.figures[f"{label}.h_w_m2k"] = stated(
                    row["h_w_m2k"], row.get("h_source") or source, f"{label}.h_w_m2k", "W/(m2 K)")
            self.films.append((ce.number_or_formula(row["h_w_m2k"], f"{label}.h_w_m2k"),
                               ce.number_or_formula(row["ambient_c"], f"{label}.ambient_c")))
            films.append({"faces": row.get("faces"), "h_w_m2k": 1.0, "h_source": "kernel", "ambient_c": 0.0})
        self.air = []                               # (run, body, film's index)
        for n, row in enumerate(ti._entries(spec.get("air"), "heat.air", ("run", "bodies"))):
            if not row.get("run"):
                raise NotMeasured(f"heat.air[{n}] is {{run, bodies}}: the name of a `flow` in `runs`, and "
                                  f"the bodies its air cools (all of them unless named)")
            wanted = row.get("bodies") or self.names
            for body in [wanted] if isinstance(wanted, str) else wanted:
                if body not in self.names:
                    raise NotMeasured(f"heat.air[{n}] names {body!r}, which is not in `heat.bodies` "
                                      f"{self.names}")
                self.air.append((str(row["run"]), body, len(films)))
                films.append({"faces": f"{body}:faces()", "h_w_m2k": 1.0, "h_source": "kernel",
                              "ambient_c": 0.0})
        start = spec.get("start_c")
        if start is None or start == {}:
            raise NotMeasured("`heat.start_c` is needed: the temperature it starts at, deg C, or "
                              "{body: deg C}")
        if isinstance(start, dict):
            missing = [n for n in self.names if n not in start]
            if missing:
                raise NotMeasured(f"`heat.start_c` gives no temperature for {', '.join(missing)}")
            starts = {n: ti._number(start[n], f"heat.start_c.{n}") for n in self.names}
        else:
            starts = dict.fromkeys(self.names, ti._number(start, "heat.start_c"))

        self.case = Case(mdl, spec.get("temperatures"), heat, films, figures, source,
                         More(mdl, radiation=spec.get("radiation"), contacts=spec.get("contacts"),
                              transient={"duration_s": duration, "start_c": 0.0, "step_s": duration / 2},
                              infill=spec.get("infill"), materials=spec.get("materials"), source=source,
                              density=(spec.get("density_g_cm3"), spec.get("density_source")),
                              cp=(spec.get("cp_j_kgk"), spec.get("cp_source"))))
        self.figures.update({k: v for k, v in self.case.named_figures().items()
                             if not k.startswith("convection[")})
        self.h, self.size_was = mesh_size(mdl, spec.get("mesh_mm"))
        work = tempfile.mkdtemp(prefix="athena-fem-")
        try:
            setup = Setup(mdl, self.h, [], [], [], False, None, work, deadline, need_support=False)
            built = Built(self.case, setup)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.notes, self.words, self.extra = built.notes, built.words, built.estimates
        pb = built.asm.pb
        regions = np.asarray(pb.regions)
        tets = np.asarray(pb.tets)
        owner = {r: b for r, b in mdl.region_body.items()}
        body_of = np.array([owner[r] for r in regions.tolist()])
        self.nodes, self.tets = np.asarray(pb.nodes), tets
        self.mine = [np.unique(tets[body_of == b]) for b in range(len(self.names))]
        empty = [n for n, m in zip(self.names, self.mine) if not len(m)]
        if empty:
            raise NotMeasured(f"{empty[0]} has no volume of its own in the mesh")
        # a node's share of each body's volume, for its mean
        base = built.asm
        shares = []
        for b in range(len(self.names)):
            w = np.zeros(base.size)
            np.add.at(w, tets[body_of == b], base.volume[body_of == b] @ hs._TET_N)
            shares.append(w / w.sum())
        self.shares = np.array(shares)
        loads, faces = [], iter(pb.flux)
        for kind, _, where, _ in self.case.heat:
            v = np.zeros(base.size)
            if kind == "body":
                pick = body_of == where
                np.add.at(v, tets[pick], base.volume[pick] @ hs._TET_N)
                v /= base.volume[pick].sum()
            else:
                tris = np.asarray(next(faces)[0])
                area, _ = hs.face_areas(base.nodes, tris)
                np.add.at(v, tris, area @ hs._TRI_N)
                v /= area.sum()
            loads.append(v)
        self.march = March(pb, loads)
        temps = np.zeros(base.size)
        for b, name in enumerate(self.names):
            temps[self.mine[b]] = starts[name]
        self.begin = self.march.start(temps)
        self.closes_by = bool(len(self.march.asm.fixed))

    def formulas(self):
        return [*self.watts, *(f for pair in self.films for f in pair)]

    def stats(self, temps):
        out = {}
        for b, name in enumerate(self.names):
            t = temps[self.mine[b]]
            out[name] = {"max": float(t.max()), "min": float(t.min()), "spread": float(np.ptp(t)),
                         "mean": float(self.shares[b] @ temps)}
        return out

    def blow(self, blends, temps):
        """[(h, air deg C)] of the films that a `flow` drives. *blends* is {run: its `exchange` at
        this instant}. What leaves a body is `fixed + sum_j G_ij (T_j - room)`: its own film G_ii on
        air that the other bodies have warmed."""
        surface = {(run, body): self.march.surface(film, temps) for run, body, film in self.air}
        out = []
        for run, body, film in self.air:
            got = blends[run]
            if body not in got["bodies"]:
                raise NotMeasured(f"heat.air: the flow {run!r} has no body {body!r}, only "
                                  f"{got['bodies']}")
            i, room = got["bodies"].index(body), got["room_c"]
            own = got["w_per_k"][i][i]
            if not own > 0:
                raise NotMeasured(f"heat.air: {body} touches no fluid in the flow {run!r}")
            warmed = got["fixed_w"][i] + sum(
                got["w_per_k"][i][j] * (surface[run, other] - room)
                for j, other in enumerate(got["bodies"]) if j != i and (run, other) in surface)
            out.append((own / (self.march.areas[film] * 1e-6), room - warmed / own))
        return out

    def balance(self, end):
        """J in, out and stored, and whether they close."""
        j, stored = self.march.joules, self.march.stored(self.begin, end)
        off = j["in"] - j["out"] - stored
        whole = max(j["in"], j["out"], abs(stored), 1e-9)
        return {"in_j": _s(j["in"]), "out_j": _s(j["out"]), "stored_j": _s(stored),
                "closes": None if self.closes_by else bool(abs(off) <= 0.01 * whole)}


def _s(x):
    return float(f"{x:.6g}") if math.isfinite(x) else None


def guard(work):
    try:
        return work()
    except hs.DidNotSettle as exc:
        raise fem.Unavailable(f"the heat could not be marched: {exc}") from None
