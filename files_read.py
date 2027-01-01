"""`kernel/athena_kernel/files_read.py` as the harness imports it: one file for both sides."""
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    __name__, Path(__file__).resolve().parent / "kernel" / "athena_kernel" / "files_read.py")
_module = importlib.util.module_from_spec(_spec)
sys.modules[__name__] = _module
_spec.loader.exec_module(_module)
