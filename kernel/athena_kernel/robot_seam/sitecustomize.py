"""First on the import path of every program a dynamics run starts, so that every Python in it, and
every Python those start, is held to the simulation's clock with nothing changed in its code
(docs/sim/robot_code.md). Then the environment's own `sitecustomize`, if it has one."""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))


def _chain():
    import importlib.util
    for folder in sys.path:
        path = os.path.join(folder or ".", "sitecustomize.py")
        if os.path.abspath(folder or ".") != _here and os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("sitecustomize", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return


if os.environ.get("INTUITION_SIM"):
    import _intuition_clock
    _intuition_clock.install()
_chain()
