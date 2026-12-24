"""One section polar in a process of its own, so that several are solved side by side.

THIS FILE IS THE CHILD. `airfoil_polar.solve_many` starts it with the kernel's own Python:

    python -I polar_host.py        stdin: one JSON case; stdout: `airfoil_polar._solve`'s answer

It runs only this package's arithmetic, on numbers. No FreeCAD."""
import json
import os
import sys
import time
import types

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    package = types.ModuleType("athena_kernel")
    package.__path__ = [here]
    sys.modules["athena_kernel"] = package
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    import importlib

    import numpy as np
    polar = importlib.import_module("athena_kernel.airfoil_polar")
    case = json.load(sys.stdin)
    left = case["seconds"]
    got = polar._solve(np.array(case["coords"], float), case["reynolds"], case["mach"], None, case["ncrit"],
                       tuple(case["trip"]), None if left is None else time.monotonic() + left, case["panels"])
    json.dump(got, out)
    out.flush()
