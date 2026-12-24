"""A file with `step(t, sensors, state)` run as a program, so several can run together, each at its
own rate: the few lines a program over the seam needs. Started by `controller_programs.py`:

    python _intuition_step.py <file> <function> <rate or 0 for the file's RATE_HZ> [folders...]
"""
import importlib.util
import os
import random
import sys

import intuition_sim as sim


def main(argv):
    path, function, rate, roots = argv[1], argv[2], float(argv[3]), argv[4:]
    folder = os.path.dirname(path)
    sys.path[:0] = [folder] + [r for r in roots if r != folder]
    spec = importlib.util.spec_from_file_location("controller", path)
    module = importlib.util.module_from_spec(spec)
    module.log = sim.log
    sys.modules["controller"] = module
    spec.loader.exec_module(module)
    step = getattr(module, function, None)
    if not callable(step):
        raise AttributeError(f"{path} defines no {function}(t, sensors, state)")
    rate = rate or float(getattr(module, "RATE_HZ", 0))
    if not rate > 0:
        raise ValueError(f"{path} states no RATE_HZ and the call no rate_hz")
    io = {**sim.info(), "rate_hz": rate}
    random.seed(io["seed"])
    state = {}
    if callable(getattr(module, "setup", None)):
        state = module.setup(io)
        state = {} if state is None else state
    k, began = 0, sim.now()
    while True:
        commands = step(sim.now(), sim.readings(), state)
        for name, command in (commands or {}).items():
            for field, value in command.items():
                sim.write(name, **{field: value})
        k += 1
        sim.wait_until(began + k / rate)


if __name__ == "__main__":
    main(sys.argv)
