"""`flow`'s `detail` and what each part's answer can be trusted to (docs/sim/cooling.md, `flow`).

`detail` says WHERE a finer answer is wanted, as boxes in space with a cell size each. It names
no solver: `lines` turns it into the box cells' own uneven widths, and another solver would turn
the same boxes into its own mesh.

No FreeCAD and nothing but numpy: `tests/test_flow_detail.py`."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: `level` -> cells across the middle one of the region's three sizes (a wing's chord, a plate's
#: width). Long bodies may have cells this many times longer along their length.
LEVELS = {"coarse": 10, "normal": 20, "fine": 40}
LONGER = 4.0
#: How much wider a cell may be than the one before it, going away from a fine region.
GROW = 1.2
#: How far past what it names a fine region reaches, in its own cells.
MARGIN = 3.0
#: Two grids: the finer's error is taken as this many times what changed. Roache's grid
#: convergence index (J. Fluids Eng. 116, 1994): 3 / (r^p - 1), here with r = 1.4 and p = 2; its
#: factor of 3 is for exactly this, two grids and no proof that the order is reached.
COARSER = 1.4
SAFETY = 3.0 / (COARSER ** 2 - 1)
#: Up to these, "good" and "rough"; above, a figure not to lean on.
GOOD, ROUGH = 0.05, 0.25
#: What two grids cannot show, since both have it.
NOT_SEEN = ("two grids show the error of the cells alone. Both share the turbulence model's, a "
            "staircase's in place of a smooth skin, a domain too small round the bodies, and what "
            "was put in")


#: The share of a body's skin that may lie across the axes before two grids are not believed on
#: their own, and what was measured where it does (docs/sim/cooling.md, `flow`).
SLANTED = 0.05
STAIRS = ("where a skin is slanted or round, box cells make a staircase of it on every grid. Measured on one "
          "wing section (NACA 0012 at 4 degrees, Reynolds 6 million, 200 cells along its chord): 28 % too "
          "little lift and 5 times the drag, though two grids agreed on the force to about 6 %. For a "
          "smooth body's own lift and drag use a method that follows its skin")


@dataclass
class Region:
    """A box (mm) that is to have cells no larger than `cell` (mm along each axis)."""
    lo: np.ndarray
    hi: np.ndarray
    cell: np.ndarray
    what: str


def level_cell(size, level):
    """mm along each axis for a region of *size* at a *level*."""
    size = np.asarray(size, float)
    cell = float(np.sort(size)[1]) / LEVELS[level]
    return np.clip(size / LEVELS[level], cell, LONGER * cell)


def lines(lo, hi, base, regions, pins=(), coarser=1.0):
    """The cells' edges along one axis from *lo* to *hi*: cells of *base*, down to each region's
    own (*regions*: (from, to, cell)) and gently up again. *pins*: places that should be an
    edge, most wanted first (a body's flat ends, so that a box is its own size); one too near
    another is dropped. *coarser*: every cell this much larger, for the second grid."""
    x = np.linspace(lo, hi, 20001)

    def size_at(x):
        size = np.full(np.shape(x), float(base))
        for a, b, cell in regions:
            a, b = a - MARGIN * cell, b + MARGIN * cell
            size = np.minimum(size, cell + (GROW - 1) * np.maximum(np.maximum(a - x, x - b), 0))
        return size * coarser

    marks = [lo, hi]
    for p in pins:
        if lo < p < hi and min(abs(p - m) for m in marks) > 0.6 * float(size_at(p)):
            marks.append(float(p))
    marks.sort()
    out = [lo]
    for a, b in zip(marks, marks[1:]):
        spots = np.concatenate([[a], x[(x > a) & (x < b)], [b]])
        size = size_at(spots)
        count = np.concatenate([[0], np.cumsum(np.diff(spots) * 0.5 * (1 / size[1:] + 1 / size[:-1]))])
        n = max(1, int(np.rint(count[-1])))
        out += list(np.interp(np.linspace(0, count[-1], n + 1), count, spots)[1:])
    out[-1] = hi
    if len(out) < 3:
        out = [lo, (lo + hi) / 2, hi]
    return np.array(out)


def reach_upstream(region, others, way, wide=0.25):
    """The wake that *region* (lo, hi) stands in, by where the bodies are: for each of *others*
    ({name: (lo, hi)}) that lies up the flow (*way*: a unit step along one axis) with its outline
    in line, the box from it to the region: {name: (lo, hi)}."""
    a = int(np.flatnonzero(way)[0])
    sign, across, out = way[a], [x for x in range(3) if x != a], {}
    lo, hi = region
    for name, (low, high) in others.items():
        ahead = (high[a] <= lo[a] + 1e-6) if sign > 0 else (low[a] >= hi[a] - 1e-6)
        room = [wide * (high[x] - low[x]) for x in range(3)]
        if not ahead or any(low[x] - room[x] >= hi[x] or high[x] + room[x] <= lo[x] for x in across):
            continue
        a_lo, a_hi = np.minimum(low, lo), np.maximum(high, hi)
        for x in across:                        # as wide as the body that makes it
            a_lo[x], a_hi[x] = low[x] - room[x], high[x] + room[x]
        a_lo[a], a_hi[a] = (high[a], hi[a]) if sign > 0 else (lo[a], low[a])
        out[name] = (a_lo, a_hi)
    return out


def _words(share):
    return "good to about" if share <= GOOD else "rough, to about" if share <= ROUGH else \
        "NOT TO BE USED, off by about"


def _percent(share):
    return "0.1 %" if share < 1e-3 else f"{100 * share:.2g} %"


def trust(name, fine, coarse, largest):
    """What one body's figures can be trusted to, from two grids. *fine* and *coarse*: {force:
    N along each axis, rise: its hottest over the inlet or None, across: cells across it, or
    None, slanted: the share of its skin that no cell's face lies along, unsteady: N along each
    axis its mean still moved by, where wakes swing}; *largest*: the size of
    the largest force on any body, so that a body with next to none is not judged by a share of
    nothing."""
    slanted = fine.get("slanted") or 0.0
    stairs = slanted > SLANTED and largest > 0
    f, g = np.asarray(fine["force"], float), np.asarray(coarse["force"], float)
    size, moved = float(np.linalg.norm(f)), np.abs(f - g)
    out = {"body": name, "force_n_on_coarser_cells": [float(f"{v:.5g}") for v in g]}
    words, worst = [], 0.0
    if largest > 0:
        within = SAFETY * moved
        if fine.get("unsteady") is not None:
            still = np.asarray(fine["unsteady"], float)
            within = within + still
            out["force_still_moving_n"] = [float(f"{v:.3g}") for v in still]
        out["force_good_to_n"] = [float(f"{v:.3g}") for v in within]
        share = float(np.linalg.norm(within)) / max(size, 0.05 * largest)
        out["force_good_to"], worst = round(share, 4), share
        said = f"force {_words(share)} {_percent(share)}" if not stairs or share > ROUGH else \
            f"force rough: about {_percent(share)} from the size of the cells"
        if size < 0.05 * largest:
            said += " of a twentieth of the largest body's (its own is next to nothing)"
        else:
            # a small part of the force along one axis may be far worse than the whole
            bad = [f"{'xyz'[a]} {f[a]:.3g} +- {within[a]:.2g} N" for a in range(3)
                   if abs(f[a]) > 0.01 * size and within[a] > max(1.5 * share, GOOD) * abs(f[a])]
            if bad:
                said += f" ({', '.join(bad)})"
        words.append(said)
    if fine.get("rise") is not None and coarse.get("rise") is not None:
        share = SAFETY * abs(fine["rise"] - coarse["rise"]) / max(abs(fine["rise"]), 1e-6)
        out["rise_c_on_coarser_cells"] = round(float(coarse["rise"]), 3)
        out["rise_good_to"], worst = round(share, 4), max(worst, share)
        words.append(f"temperature rise {_words(share)} {_percent(share)}")
    out["good_to"] = round(worst, 4)
    out["verdict"] = "good" if worst <= GOOD else "rough" if worst <= ROUGH else "not to be used"
    if stairs:
        # both grids have a staircase there, so what they agree on is not yet right
        out["slanted_share"] = round(slanted, 3)
        out["verdict"] = "rough" if out["verdict"] == "good" else out["verdict"]
        words.append(f"{100 * slanted:.0f} % of its skin is slanted or round, a staircase on both grids, and what "
                     f"that costs is NOT in it (`convergence.staircase`)")
    across = fine.get("across")
    if across is not None and across < 8:
        words.append(f"only {across:.2g} cells across its thinnest way, so its shape is a rough one")
    out["words"] = f"{name}: " + "; ".join(words or ["nothing acts on it"])
    return out
