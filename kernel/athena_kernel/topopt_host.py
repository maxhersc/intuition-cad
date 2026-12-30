"""One topology solve in a process of its own.

THIS FILE IS THE CHILD. `topology._solve_all` starts it with the kernel's own Python:

    python -I topopt_host.py <in.npz> <out.npz>

For two reasons: numpy's threads are fixed when it loads, and with more than one of them
these many small products take four times as long whenever another program is busy
(2026-12-30: 8 s against 31 s); and several shapes are then solved side by side. It runs
only `topopt`'s arithmetic, on arrays. No FreeCAD."""
import json
import os
import sys

import numpy as np


def solved(given, heat, nu, volume, radius, max_iterations, seconds, size):
    """{filtered, history, stopped, share, peak, full, solid} of one problem's arrays."""
    import time

    import topopt
    end = None if seconds is None else time.monotonic() + seconds
    n, forces = tuple(int(k) for k in given["n"]), list(given["forces"])
    full = topopt.full_compliance(n, given["design"], given["solid"], forces, given["fixed"], nu, heat)
    more: dict = {}
    dens, history, stopped = topopt.optimize(
        n, given["design"], given["solid"], forces, given["fixed"], volume, radius, nu=nu,
        max_iterations=max_iterations, deadline=end, out=more, heat=heat, size=size)
    return {"filtered": more["filtered"], "history": history, "stopped": stopped,
            "share": more["share"], "peak": more["peak"], "full": full,
            "solid": int((dens > 0.5).sum())}


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    with np.load(sys.argv[1]) as given:
        given = dict(given)
    got = solved(given, **json.loads(str(given.pop("how"))))
    field = got.pop("filtered")
    np.savez(sys.argv[2], filtered=field, rest=json.dumps(got))
