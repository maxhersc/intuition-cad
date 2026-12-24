"""The one guard that is left where a caller raises a default limit: memory.

Time is the caller's to spend. A size default (`flow`'s cells, `coupled`'s steps) is raised by an
argument, and the only thing still refused is what would not fit in the memory that is free now,
with both figures said.

No FreeCAD and nothing but the standard library, so it is testable."""
from __future__ import annotations

import os
import subprocess
import sys

#: The share of the free memory one run may be expected to take.
SHARE = 0.8


def free_bytes():
    """The memory that can be had now without swapping, or None when it cannot be told (then
    nothing is refused for it)."""
    stated = os.environ.get("AI_CAD_FREE_MEMORY_MB", "").strip()
    try:
        if stated:
            return float(stated) * 1e6
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="ascii") as fh:
                for line in fh:
                    if line.startswith("MemAvailable:"):
                        return float(line.split()[1]) * 1024
        elif sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = int(out.split("page size of")[1].split()[0])
            pages = {line.split(":")[0]: int(line.split(":")[1].strip().rstrip("."))
                     for line in out.splitlines()[1:] if ":" in line and "Pages" in line}
            return float(page * sum(pages.get(f"Pages {k}", 0)
                                    for k in ("free", "inactive", "speculative", "purgeable")))
        elif os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "page_total", "page_free",
                                                      "virtual_total", "virtual_free", "extended")]
            status = Status(length=ctypes.sizeof(Status))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return float(status.free)
    except Exception:       # noqa: BLE001 — not being told is not a reason to refuse
        pass
    return None


def too_big(need_bytes):
    """Words when *need_bytes* would not fit in what is free, else None."""
    free = free_bytes()
    if free is None or need_bytes <= SHARE * free:
        return None
    return (f"it is expected to need about {need_bytes / 1e9:.2g} GB and {free / 1e9:.2g} GB is free "
            f"(a run is let take {100 * SHARE:.0f} % of that)")
