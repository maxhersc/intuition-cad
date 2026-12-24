"""Sections and polars the two lift solvers' tests stand on, made here so that they need neither the
shape nor the section solver: a 4-digit section by its published formula, and a polar that is a
formula (not any real section's) with the interface of `airfoil_polar.PolarTable`."""
import math

import numpy as np


def naca4(digits, n=80):
    """(2 n - 1, 2) coordinates of a NACA 4-digit section (NACA report 460), closed at the edge."""
    m, p, t = int(digits[0]) / 100, int(digits[1]) / 10 or 0.4, int(digits[2:]) / 100
    x = (1 - np.cos(np.linspace(0, np.pi, n))) / 2
    half = 5 * t * (0.2969 * np.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
    fore, share = x < p, np.where(x < p, m / p ** 2, m / (1 - p) ** 2)
    line = share * np.where(fore, 2 * p * x - x ** 2, 1 - 2 * p + 2 * p * x - x ** 2)
    turn = np.arctan(share * 2 * (p - x))
    upper = np.column_stack([x - half * np.sin(turn), line + half * np.cos(turn)])
    lower = np.column_stack([x + half * np.sin(turn), line - half * np.cos(turn)])
    return np.vstack([upper[::-1], lower[1:]])


class Formula:
    """cl straight in alpha to a rounded top, cd a parabola in cl that falls with Reynolds number;
    past the top a flat plate, told as outside."""

    mach = 0.0

    def __init__(self, slope=2 * math.pi, zero_deg=0.0, top=1.4, cd0=0.008, rise=0.008, power=-0.2,
                 re0=1e6):
        self.slope, self.zero, self.top = slope, zero_deg, top
        self.cd0, self.rise, self.power, self.re0 = cd0, rise, power, re0
        self.asked = []

    def at(self, station, re, alpha_deg):
        self.asked.append(station)
        a = math.radians((alpha_deg - self.zero + 180) % 360 - 180)
        line = self.slope * a
        size, top = abs(line), self.top
        knee = 0.8 * top
        peak = knee + 2 * (top - knee)                 # where the parabola from the knee is level
        cd = self.cd0 * (re / self.re0) ** self.power
        if size <= knee:
            cl = size
        elif size <= peak + 0.3:
            cl = top - (peak - size) ** 2 / (4 * (top - knee))
        else:
            s = abs(math.sin(a))
            return (math.copysign(2 * s * math.cos(a), a), cd + 2 * s ** 2, 0.0, False)
        return math.copysign(cl, a), cd + self.rise * cl ** 2, 0.0, True


class Rows:
    """A polar read from published rows (alpha, cl, cd), straight between them; outside, a flat
    plate that is told as such."""

    mach = 0.0

    def __init__(self, *rows):
        self.rows = np.array(rows, float)

    def at(self, station, re, alpha_deg):
        a, r = (alpha_deg + 180) % 360 - 180, self.rows
        if r[0, 0] <= a <= r[-1, 0]:
            return float(np.interp(a, r[:, 0], r[:, 1])), float(np.interp(a, r[:, 0], r[:, 2])), 0.0, True
        s, c = math.sin(math.radians(a)), math.cos(math.radians(a))
        return 2 * s * c, 0.02 + 2 * s * s, 0.0, False
