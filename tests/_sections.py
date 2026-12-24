"""Airfoil sections for the tests of the section solver, in the kernel's order (trailing edge, upper
side, nose, lower side)."""
import numpy as np


def naca4(code, points=160):
    """A four-digit NACA section by its formula, with the formula's own blunt trailing edge."""
    m, p, t = int(code[0]) / 100, int(code[1]) / 10, int(code[2:]) / 100
    x = 0.5 * (1 - np.cos(np.linspace(0, np.pi, points // 2 + 1)))
    half = 5 * t * (0.2969 * np.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
    line = slope = 0 * x
    if m:
        ahead = x < p
        line = np.where(ahead, m / p ** 2 * (2 * p * x - x * x), m / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x * x))
        slope = np.where(ahead, 2 * m / p ** 2 * (p - x), 2 * m / (1 - p) ** 2 * (p - x))
    a = np.arctan(slope)
    upper = np.c_[x - half * np.sin(a), line + half * np.cos(a)]
    lower = np.c_[x + half * np.sin(a), line - half * np.cos(a)]
    return np.vstack([upper[::-1], lower[1:]])


def flapped(coords, hinge, deg):
    """The section with its back part turned down by *deg* about the middle of its thickness at *hinge*."""
    c = np.array(coords, float)
    nose = int(c[:, 0].argmin())
    ys = np.interp(hinge, c[nose::-1, 0], c[nose::-1, 1]), np.interp(hinge, c[nose:, 0], c[nose:, 1])
    pivot, a = np.array([hinge, sum(ys) / 2]), -np.radians(deg)
    back = c[:, 0] > hinge
    c[back] = (c[back] - pivot) @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]) + pivot

    def falling(side):
        out = [side[0]]
        for p in side[1:]:
            if p[0] < out[-1][0] - 1e-6:
                out.append(p)
        return np.array(out)
    return np.vstack([falling(c[:nose + 1]), falling(c[:nose - 1:-1])[::-1][1:]])


# NASA TM-4062 (McGhee, Walker and Millard 1988), table I: the design coordinates with the thickened edge
_UPPER = """0 0 .00043 .00233 .00518 .00932 .01423 .01727 .02748 .02562 .04493 .03408 .06643 .04238 .09185 .05033
.12093 .05775 .15345 .06448 .18907 .07037 .22742 .07528 .26813 .07908 .31078 .08157 .35505 .08247 .40077 .08173
.44767 .07937 .49548 .07547 .54393 .07020 .59272 .06390 .64137 .05697 .68922 .04975 .73567 .04248 .78007 .03540
.82183 .02867 .86035 .02242 .89510 .01678 .92553 .01183 .95128 .00763 1 .00083"""
_LOWER = """.00092 -.00287 .00717 -.00682 .01890 -.01017 .03597 -.01265 .05827 -.01425 .08568 -.01500 .11800 -.01502
.15490 -.01442 .19598 -.01328 .24083 -.01177 .28892 -.00998 .33968 -.00803 .39252 -.00605 .44678 -.00410
.50182 -.00228 .55693 -.00065 .61147 .00073 .66472 .00187 .71602 .00268 .76475 .00320 .81027 .00342
.85202 .00337 .88943 .00307 .92205 .00258 .94942 .00197 1 -.00083"""
EPPLER_387 = np.vstack([np.array(_UPPER.split(), float).reshape(-1, 2)[::-1],
                        np.array(_LOWER.split(), float).reshape(-1, 2)])
