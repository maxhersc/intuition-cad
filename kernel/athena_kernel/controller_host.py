"""The person's controller, run in a process of its own (CONTROLLER_SIM.md 3).

THIS FILE IS THE CHILD. The dynamics engine (`dyn_control.py`, inside
`dyn_engine.py`'s process) starts it with its own Python:

    python3 -I controller_host.py <controllers/name.py>

and talks to it over the child's stdin and stdout, one JSON object per line,
one round trip per control step:

    child  -> {"ready": true, "rate_hz": RATE_HZ or null}     after the import
    engine -> {"setup": io}          child -> {"ok": true}
    engine -> {"t": t, "s": {sensor: value}}
    child  -> {"c": {actuator: command}, "log": [[name, t, value]], "us": µs}
    engine closes stdin              the child exits

An import, `setup()` or `step()` that raises is answered
`{"error": "Type: message", "line": n, "code": "the line", "where": "file:line"}`
and the child exits; the engine ends the run there and says so.

THE CONTROLLER IS THE PERSON'S OWN CODE in the person's own project, run as
`python controllers/arm.py` would be: NOT fenced as an agent's kernel script
is (`sandbox.py`), and this process is not a security boundary. What it is:
a crash or a hang here never takes the engine or the kernel with it, and the
engine gives each call a time limit of its own.

Stdout belongs to the protocol: the protocol keeps a duplicate of fd 1 and fd
1 is pointed at stderr before the controller is imported, so a `print` in the
controller goes to stderr, which the engine keeps and shows the end of.

The controller's own folder is put first on `sys.path` (so it can import a
helper beside it) and is the working directory. `random` is seeded with the
call's seed before `setup()`, and numpy's global generator too when numpy is
there. `log(name, value)` is in the controller's scope.
"""
import importlib.util
import json
import math
import os
import random
import sys
import time
import traceback


def _plain(x):
    """A value JSON can carry: numpy scalars and arrays become numbers and
    lists; anything else its text."""
    for attr in ("item", "tolist"):
        f = getattr(x, attr, None)
        if callable(f):
            try:
                return f()
            except Exception:
                pass
    return str(x)


def unpacked(x):
    """A reading with every packed array (`dyn_control.packed`) as a numpy array, or as nested lists
    where this Python has no numpy."""
    if isinstance(x, list):
        return [unpacked(v) for v in x] if any(isinstance(v, (dict, list)) for v in x) else x
    if not isinstance(x, dict):
        return x
    if set(x) != {"array", "dtype", "shape"}:
        return {k: unpacked(v) for k, v in x.items()}
    import base64
    raw = base64.b64decode(x["array"])
    try:
        import numpy
        return numpy.frombuffer(raw, dtype=numpy.dtype(x["dtype"]).newbyteorder("<")).reshape(x["shape"]).copy()
    except ImportError:
        import struct
        code = {"uint8": "B", "int8": "b", "uint16": "H", "int16": "h", "uint32": "I", "int32": "i", "int64": "q",
                "uint64": "Q", "float16": "e", "float32": "f", "float64": "d", "bool": "?"}[x["dtype"]]
        flat = list(struct.unpack(f"<{len(raw) // struct.calcsize(code)}{code}", raw))
        for n in reversed(x["shape"][1:]):
            flat = [flat[i:i + n] for i in range(0, len(flat), n)]
        return flat


def _where(exc, path):
    """(line, code) of the deepest frame of *exc* in the controller's file."""
    line, code = None, ""
    for frame in traceback.extract_tb(exc.__traceback__):
        if os.path.abspath(frame.filename) == path:
            line, code = frame.lineno, (frame.line or "").strip()
    if line is None and isinstance(exc, SyntaxError) and exc.lineno:
        line, code = exc.lineno, (exc.text or "").strip()
    return line, code


def _follow():
    """Say which files this process reads (`files_read.py`), to whoever asked."""
    at = importlib.util.spec_from_file_location(
        "athena_files_read", os.path.join(os.path.dirname(os.path.abspath(__file__)), "files_read.py"))
    module = importlib.util.module_from_spec(at)
    at.loader.exec_module(module)
    module.follow()


def main(argv):
    path = os.path.abspath(argv[1])
    _follow()
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1, newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    inp = sys.stdin

    def say(obj):
        out.write(json.dumps(obj, default=_plain) + "\n")
        out.flush()

    def failed(exc, stage):
        line, code = _where(exc, path)
        say({"error": f"{type(exc).__name__}: {exc}", "line": line, "code": code,
             "stage": stage, "where": f"{os.path.basename(path)}:{line}" if line else None,
             "traceback": traceback.format_exc()[-1500:]})

    folder = os.path.dirname(path)
    sys.path.insert(0, folder)
    try:
        os.chdir(folder)
    except OSError:
        pass
    logs = []
    now = [0.0]

    def log(name, value):
        """Add a trace to the run's series file: *name* against simulated time."""
        logs.append([str(name), now[0], value])

    try:
        spec = importlib.util.spec_from_file_location("controller", path)
        module = importlib.util.module_from_spec(spec)
        module.log = log
        sys.modules["controller"] = module
        spec.loader.exec_module(module)
        step = getattr(module, "step", None)
        if not callable(step):
            raise AttributeError("the controller defines no step(t, sensors, state)")
    except BaseException as exc:          # its import is its own code too
        failed(exc, "import")
        return 0
    rate = getattr(module, "RATE_HZ", None)
    say({"ready": True,
         "rate_hz": rate if isinstance(rate, (int, float)) and not isinstance(rate, bool)
         and math.isfinite(rate) else None,
         "has_setup": callable(getattr(module, "setup", None))})
    state = {}
    for raw in inp:
        msg = json.loads(raw)
        if "setup" in msg:
            io = msg["setup"]
            random.seed(io.get("seed"))
            try:
                import numpy
                numpy.random.seed(int(io.get("seed") or 0) % (2 ** 32))
            except Exception:
                pass
            try:
                if callable(getattr(module, "setup", None)):
                    got = module.setup(io)
                    state = {} if got is None else got
            except BaseException as exc:
                failed(exc, "setup")
                return 0
            say({"ok": True, "log": logs})
            logs = []
            continue
        now[0] = msg["t"]
        started = time.perf_counter()
        try:
            commands = step(msg["t"], unpacked(msg["s"]), state)
        except BaseException as exc:
            failed(exc, "step")
            return 0
        took = (time.perf_counter() - started) * 1e6
        try:
            text = json.dumps({"c": commands, "log": logs, "us": took}, default=_plain)
        except (TypeError, ValueError) as exc:
            text = json.dumps({"c": None, "bad": f"its return value could not be read "
                                                 f"({exc})", "log": [], "us": took})
        out.write(text + "\n")
        out.flush()
        logs = []
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
