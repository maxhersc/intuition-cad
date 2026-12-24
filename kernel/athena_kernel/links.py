"""A `code` link of `simulate("coupled")`: where a formula is too small, a function of
(t, values, state) in a project file, stepped with the clock like a signal. The parent's side of
`link_host.py`. No FreeCAD."""
from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import sys
import threading

HOST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "link_host.py")
#: Seconds importing the file may take, and one call unless the link says `step_limit_s`.
START_LIMIT_S = 20.0
STEP_LIMIT_S = 5.0


class LinkError(ValueError):
    """Why the code gave no numbers, in words."""


def python():
    """The Python that runs the code: the one that runs the person's controllers."""
    for var in ("AI_CAD_DYN_PYTHON", "ATHENA_ENGINE_PYTHON"):
        named = os.environ.get(var, "").strip()
        if named:
            return named
    return None if "freecad" in os.path.basename(sys.executable).lower() else sys.executable


class Process:
    """One pass of one link. `call(t, values)` -> {name: number}."""

    def __init__(self, label, path, function, state, seed, step_limit_s, left):
        self.label, self.step_limit_s, self.left = label, step_limit_s, left
        exe = python()
        if not exe:
            raise LinkError(f"{label}: no Python for the code is known (ATHENA_ENGINE_PYTHON or "
                            f"AI_CAD_DYN_PYTHON names one)")
        self.proc = subprocess.Popen([exe, "-I", HOST, path, function], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8",
                                     **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self._answer(START_LIMIT_S, "importing the file")
        self._say({"state": state, "seed": seed})
        self._answer(START_LIMIT_S, "starting")

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _say(self, obj):
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass                                  # its last line says why

    def _answer(self, limit, what):
        wait = max(0.05, min(limit, self.left()))
        try:
            line = self.lines.get(timeout=wait)
        except queue.Empty:
            self.close(kill=True)
            raise LinkError(f"{self.label}: {what} took more than {wait:.3g} s (`step_limit_s`, "
                            f"and the run's `time_limit_s`)") from None
        if line is None:
            raise LinkError(f"{self.label}: the code's process ended while {what}")
        got = json.loads(line)
        if "error" in got:
            where = f", line {got['line']} ({got['code']})" if got.get("line") else ""
            raise LinkError(f"{self.label}: {what}{where}: {got['error']}")
        return got

    def call(self, t, values):
        self._say({"t": t, "v": values})
        got = self._answer(self.step_limit_s, f"the call at t = {t:g} s").get("r")
        if not isinstance(got, dict) or not got or not all(
                isinstance(v, (bool, int, float)) and math.isfinite(v) for v in got.values()):
            raise LinkError(f"{self.label}: at t = {t:g} s it returned {str(got)[:200]}, and it is to "
                            f"return {{name: finite number}}")
        return {str(k): float(v) for k, v in got.items()}

    def close(self, kill=False):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        if kill:
            self.proc.kill()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
