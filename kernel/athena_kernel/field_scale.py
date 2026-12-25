"""Numbers to colours: the two scales every picture of a result uses, their legend, and the
way back from a colour to its number (what the tests read a picture with). numpy only.

viridis for a size, coolwarm for what has a sign with 0 in its middle: both rise steadily in
lightness, or fall away from the middle, so they read the same without red and green."""
import numpy as np

#: matplotlib's viridis (CC0) and Moreland's cool to warm, at 17 even steps, sRGB
VIRIDIS = np.array([(68, 1, 84), (72, 24, 106), (71, 45, 123), (66, 64, 134), (59, 82, 139), (51, 99, 141),
                    (44, 114, 142), (38, 130, 142), (33, 145, 140), (31, 160, 136), (40, 174, 128),
                    (63, 188, 115), (94, 201, 98), (132, 212, 75), (173, 220, 48), (216, 226, 25),
                    (253, 231, 37)]) / 255.0
COOLWARM = np.array([(59, 76, 192), (78, 104, 216), (98, 130, 234), (119, 154, 247), (141, 176, 254),
                     (163, 194, 254), (185, 208, 249), (204, 217, 237), (221, 220, 220), (236, 211, 197),
                     (245, 196, 172), (247, 176, 147), (244, 152, 122), (235, 125, 98), (221, 95, 75),
                     (202, 59, 55), (180, 4, 38)]) / 255.0
#: past either end of the scale, by lightness too: not a colour of either ramp
OVER, UNDER = np.array([255, 60, 220]) / 255.0, np.array([20, 20, 20]) / 255.0

#: name: (words, unit, has a sign)
FIELDS = {
    "von_mises": ("von Mises stress", "MPa", False),
    "principal_max": ("largest principal stress", "MPa", True),
    "principal_min": ("smallest principal stress", "MPa", True),
    **{f"stress_{c}": (f"stress {c}", "MPa", True) for c in ("xx", "yy", "zz", "xy", "yz", "zx")},
    "displacement": ("displacement", "mm", False),
    "temperature": ("temperature", "°C", False),
    "speed": ("speed", "m/s", False),
    **{f"velocity_{a}": (f"velocity along {a}", "m/s", True) for a in "xyz"},
    "pressure": ("pressure", "Pa", True),
    "friction": ("friction on the skin", "Pa", False),
    "shape": ("movement, of its largest", "", False),
}
#: a scale left to itself stops here where a few points lie far past the rest
MOST_PERCENT = 99.7


class Scale:
    def __init__(self, field, low, high, stated=False):
        self.words, self.unit, self.signed = FIELDS[field]
        self.field, self.low, self.high, self.stated = field, float(low), float(high), stated
        self.ramp = COOLWARM if self.signed else VIRIDIS

    def paint(self, values):
        """sRGB, 0 to 1, of each number."""
        values = np.asarray(values, dtype=float)
        t = (values - self.low) / (self.high - self.low)
        x = np.clip(t, 0, 1) * (len(self.ramp) - 1)
        i = np.minimum(x.astype(int), len(self.ramp) - 2)
        f = (x - i)[..., None]
        out = self.ramp[i] * (1 - f) + self.ramp[i + 1] * f
        hair = 1e-6
        out[t > 1 + hair], out[t < -hair] = OVER, UNDER
        return out

    def read(self, rgb):
        """(the number a colour stands for, how far the colour is from any of the scale's)."""
        t = np.linspace(0, 1, 4001)
        table = self.paint(self.low + t * (self.high - self.low))
        far = np.linalg.norm(table - np.asarray(rgb, dtype=float)[:3] / 255.0, axis=1)
        k = int(far.argmin())
        return self.low + t[k] * (self.high - self.low), float(far[k])


def scale_for(field, samples, asked=None):
    """The one scale for all of *samples* (arrays), so what is compared is compared."""
    every = np.concatenate([np.asarray(v, dtype=float).ravel() for v in samples] or [np.zeros(0)])
    every = every[np.isfinite(every)]
    if asked is not None:
        low, high = (float(v) for v in asked)
        if not high > low:
            raise ValueError("`range` is [lowest, highest], the second larger")
        return Scale(field, low, high, True)
    if not len(every):
        return Scale(field, 0, 1)
    least, most = float(every.min()), float(every.max())
    if FIELDS[field][2]:
        size = np.abs(every)
        top = _top(size)
        return Scale(field, -top, top)
    if field in ("von_mises", "displacement", "speed", "friction", "shape"):
        return Scale(field, 0.0, _top(every))
    return Scale(field, least, most if most - least > 1e-9 * max(abs(most), 1) else least + 1.0)


def _top(sizes):
    most, usual = float(sizes.max()), float(np.percentile(sizes, MOST_PERCENT))
    return max(usual if usual < 0.8 * most else most, 1e-12)


def clipped(scale, samples):
    """What the ends of the scale cut off, in words, or ""."""
    every = np.concatenate([np.asarray(v, dtype=float).ravel() for v in samples] or [np.zeros(0)])
    every = every[np.isfinite(every)]
    if not len(every):
        return ""
    said, hair = [], 1e-6 * (scale.high - scale.low)
    if every.max() > scale.high + hair:
        said.append(f"above {scale.high:.4g} (up to {every.max():.4g}) is pink")
    if every.min() < scale.low - hair:
        said.append(f"below {scale.low:.4g} (down to {every.min():.4g}) is black")
    return ", ".join(said)
