"""The heat in bodies marched one step at a time, with watts and films that something else
sets at each step (`coupled.py`). The matrices and the time scheme are `heat_solver.py`'s.

No FreeCAD in this file (`tests/test_coupled_parts.py`)."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import scipy.sparse.linalg as sla

from . import fem
from . import heat_solver as hs
from .krylov import pcg

#: Steps of the conjugate gradients a factorised matrix may need before it is made again: it
#: is an old step's, and the films have changed since.
STALE = 25


class March:
    """A `heat_solver.Problem` whose `films` are each driven by a stated h and air temperature
    (their own are ignored), and whose heat is *loads* [vector for 1 W]."""

    def __init__(self, pb, loads):
        self.films = pb.films
        self.asm = asm = hs.Assembled(replace(pb, films=[], flux=[], sources={}))
        nodes = np.asarray(pb.nodes, float)
        self.loads = np.array(loads, float).reshape(len(loads), asm.size) * fem.W_TO_DECK
        self.matrices, self.vectors, self.areas = [], [], []
        for f in pb.films:
            area, _ = hs.face_areas(nodes, f.tris)
            self.matrices.append(fem.W_M2_TO_DECK * hs._blocks(
                f.tris, np.einsum("np,pi,pj->nij", area, hs._TRI_N, hs._TRI_N), asm.size))
            v = np.zeros(asm.size)
            np.add.at(v, f.tris, area @ hs._TRI_N)
            self.vectors.append(fem.W_M2_TO_DECK * v)
            self.areas.append(float(area.sum()))
        self.mass = asm.mass()
        self.lu, self.made = None, 0
        self.joules = {"in": 0.0, "out": 0.0}

    def start(self, temps):
        temps = np.array(temps, float)
        temps[self.asm.fixed] = self.asm.held
        return temps

    def surface(self, film, temps):
        """The mean temperature over one film's faces."""
        return float(self.vectors[film] @ temps) / (fem.W_M2_TO_DECK * self.areas[film])

    def _solve(self, a, b, guess):
        asm = self.asm
        rows = a[asm.free]
        right, inner = b[asm.free], rows[:, asm.free]
        out = guess.copy()
        if len(asm.fixed):
            right = right - rows[:, asm.fixed] @ asm.held
            out[asm.fixed] = asm.held
        if inner.shape[0] > hs.DIRECT:
            d = 1 / inner.diagonal()
            x, there = pcg(inner, right, guess[asm.free], lambda r: d * r, 1e-9, 20_000)
        else:
            there = False
            if self.lu is not None:
                x, there = pcg(inner, right, guess[asm.free], self.lu.solve, 1e-9, STALE)
            if not there:
                self.lu, self.made = sla.splu(inner.tocsc()), self.made + 1
                x, there = self.lu.solve(right), True
        if not there or not np.isfinite(x).all():
            raise hs.DidNotSettle("a time step's temperatures could not be solved")
        out[asm.free] = x
        return out

    def advance(self, temps, dt, watts, films):
        """The temperatures *dt* seconds on, under *watts* (one per load) and *films*
        [(h W/(m2 K), air deg C)], held through the step."""
        add = sum((h * m for (h, _), m in zip(films, self.matrices)), 0 * self.mass)
        push = np.array(watts, float) @ self.loads if len(self.loads) else np.zeros(self.asm.size)
        push = push + sum((h * air * v for (h, air), v in zip(films, self.vectors)), 0.0)
        gamma = hs.GAMMA

        def stage(guess, base):
            for _ in range(hs.MAX_PASSES):
                a, b = self.asm.system(guess, 0.0)
                new = self._solve((a + add + self.mass / (gamma * dt)).tocsr(),
                                  b + push + self.mass @ base / (gamma * dt), guess)
                if self.asm.linear or np.abs(new - guess)[self.asm.used].max() < hs.SETTLED_C * 10:
                    return new
                guess = new
            raise hs.DidNotSettle("a time step did not settle")

        one = stage(temps, temps)
        two = stage(one, temps + (1 - gamma) / gamma * (one - temps))
        for share, t in ((1 - gamma, one), (gamma, two)):
            for w in [*watts, *self.film_flows(t, films),
                      *(q for q, *_ in self.asm.flows(t)["radiation"])]:
                self.joules["in" if w > 0 else "out"] += abs(w) * share * dt
        return two

    def film_flows(self, temps, films):
        """W into the solid through each film."""
        return [h * (air * a * fem.W_M2_TO_DECK - float(v @ temps)) / fem.W_TO_DECK
                for (h, air), v, a in zip(films, self.vectors, self.areas)]

    def stored(self, start, end):
        """J the solids took up between two sets of temperatures."""
        return float((self.mass @ (end - start)).sum()) / fem.W_TO_DECK


def onto(nodes, tets, temps, points):
    """The field *temps* of a second-order mesh read at *points*, and how many of them lay
    outside it (those take the nearest node's)."""
    from scipy.spatial import cKDTree
    nodes, tets, points = np.asarray(nodes, float), np.asarray(tets), np.asarray(points, float)
    corner = nodes[tets[:, :4]]
    inverse = np.linalg.inv(np.moveaxis(corner[:, 1:] - corner[:, :1], 1, 2))
    tree = cKDTree(corner.mean(1))
    out, left = np.empty(len(points)), np.arange(len(points))
    for near in (8, 64, 512):
        near = min(near, len(tets))
        _, e = tree.query(points[left], k=near)
        e = np.asarray(e).reshape(len(left), near)
        r = np.einsum("pkij,pkj->pki", inverse[e], points[left][:, None] - corner[e, 0])
        inside = np.minimum(r.min(2), 1 - r.sum(2))             # below 0: outside, by that much
        best = inside.argmax(1)
        rows = np.arange(len(left))
        hit = inside[rows, best] >= -1e-6
        if hit.any():
            at, own = r[rows, best][hit], e[rows, best][hit]
            shapes = np.array([fem._tet10(*p)[0] for p in at], float)
            out[left[hit]] = np.einsum("pk,pk->p", shapes, np.asarray(temps)[tets[own]])
        left = left[~hit]
        if not len(left) or near == len(tets):
            break
    if len(left):
        used = np.unique(tets)
        out[left] = np.asarray(temps)[used[cKDTree(nodes[used]).query(points[left])[1]]]
    return out, len(left)
