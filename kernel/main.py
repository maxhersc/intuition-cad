"""Entry point of Athena's CAD kernel.

Run as `freecadcmd kernel/main.py` by `kernel_client.py`. Everything here runs
under the kernel's own Python (3.11 in FreeCAD 1.1), never under Athena's, so
this tree must not import anything from the repository root.
"""
import os
import sys

_HERE = os.environ.get("ATHENA_KERNEL_HOME") or os.path.dirname(
    os.path.abspath(sys.argv[-1] if sys.argv else __file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from athena_kernel import server  # noqa: E402

server.main()
