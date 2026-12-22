"""One real kernel, started for a test module, and the helpers to drive it.

Shared by the modules that run the actual kernel process. Importing it
starts a kernel with its own settings folder, or ends the module with a SKIP
when no kernel is installed: a fresh clone has none, and `run_tests.py`
reports the skip as such.
"""
import tempfile
import time
from pathlib import Path

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-test-"))
K = kernel_client.Kernel(autosave=TMP / "autosave.FCStd",
                         log_path=TMP / "kernel.log", home=TMP / "home",
                         store=TMP / "store")
INFO = K.start()

#: Scripts that took longer than this are listed at the end. One operation
#: here once took ten minutes and every assertion still passed.
SLOW_SECONDS = 5.0
SLOW = []


def run(script, **extra):
    started = time.monotonic()
    reply = K.request("execute_script", script=script, **{"timeout": 120, **extra})
    took = time.monotonic() - started
    if took > SLOW_SECONDS:
        SLOW.append((round(took, 1), script[:90]))
    return reply


def ok(script, **extra):
    reply = run(script, **extra)
    if reply["status"] != "success":
        print("   unexpected failure:", reply["error"])
    return reply


def refused(script):
    """The last line of the error when *script* is refused, else ''."""
    reply = run(script)
    if reply["status"] == "success":
        return ""
    return (reply["error"] or "?").splitlines()[-1]


def fresh():
    return K.request("new_document")["state"]


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def names(state):
    return [b["name"] for b in state["bodies"]]
