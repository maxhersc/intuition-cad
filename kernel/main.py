"""Entry point of Intuition CAD's CAD kernel.

Run as `freecadcmd kernel/main.py` by `kernel_client.py`. Everything here runs
under the kernel's own Python (3.11 in FreeCAD 1.1), never under Intuition CAD's, so
this tree must not import anything from the repository root.
"""
import os
import sys

# FreeCAD's embedded Python does not read PYTHONPYCACHEPREFIX itself (measured
# on 1.1.4: it wrote .pyc files into FreeCAD.app with the variable set), so it
# is applied here, before anything of ours or FreeCAD's is imported. In the
# release app that keeps bytecode out of the sealed bundle.
if os.environ.get("PYTHONPYCACHEPREFIX"):
    sys.pycache_prefix = os.environ["PYTHONPYCACHEPREFIX"]

_HERE = os.environ.get("ATHENA_KERNEL_HOME") or os.path.dirname(
    os.path.abspath(sys.argv[-1] if sys.argv else __file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from athena_kernel import server  # noqa: E402

server.main()
