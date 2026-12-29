"""`kernel/athena_kernel/faults.py` as the harness imports it: ONE file for both
sides of the bridge (the kernel labels what it raises, the harness what it
raises), and one module object here, so what a call noted is what is counted."""
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    __name__, Path(__file__).resolve().parent / "kernel" / "athena_kernel" / "faults.py")
_module = importlib.util.module_from_spec(_spec)
sys.modules[__name__] = _module
_spec.loader.exec_module(_module)
