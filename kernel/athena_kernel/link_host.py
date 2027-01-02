"""A `code` link of `simulate("coupled")`, run in a process of its own (docs/sim/coupled.md).

THIS FILE IS THE CHILD. `links.py` starts it, one for each link and each pass over the clock, so
a pass at half the step starts from nothing kept:

    python -I link_host.py <the project's .py file> <function name>

and speaks one JSON object a line:

    child  -> {"ready": true}
    parent -> {"state": the call's `state`, "seed": n}     child -> {"ok": true}
    parent -> {"t": t, "v": {name: number}}
    child  -> {"r": {name: number}}
    parent closes stdin                                    the child exits

The function is `f(t, values, state)`: `values` are the link's inputs at this instant, `state` a
dict that is the same object from one instant to the next, and it returns named numbers. What it
raises is answered {"error", "line", "code"} and the child exits.

IT IS THE PERSON'S OWN PROJECT CODE, run as `controllers/*.py` are: not fenced as a kernel script
is, and this process is not a security boundary. A crash or a hang here never takes the CAD
kernel with it. Stdout belongs to the protocol, so what the code prints goes to stderr."""
import importlib.util
import json
import os
import random
import sys
import traceback


def _plain(x):
    for attr in ("item", "tolist"):
        f = getattr(x, attr, None)
        if callable(f):
            return f()
    return str(x)


def _follow():
    """Say which files this process reads (`files_read.py`), to whoever asked."""
    at = importlib.util.spec_from_file_location(
        "athena_files_read", os.path.join(os.path.dirname(os.path.abspath(__file__)), "files_read.py"))
    module = importlib.util.module_from_spec(at)
    at.loader.exec_module(module)
    module.follow()


def main(argv):
    path, name = os.path.abspath(argv[1]), argv[2]
    _follow()
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    inp = sys.stdin

    def say(obj):
        out.write(json.dumps(obj, default=_plain) + "\n")
        out.flush()

    def failed(exc):
        line, code = None, ""
        for frame in traceback.extract_tb(exc.__traceback__):
            if os.path.abspath(frame.filename) == path:
                line, code = frame.lineno, (frame.line or "").strip()
        if line is None and isinstance(exc, SyntaxError):
            line, code = exc.lineno, (exc.text or "").strip()
        say({"error": f"{type(exc).__name__}: {exc}", "line": line, "code": code})

    sys.path.insert(0, os.path.dirname(path))
    os.chdir(os.path.dirname(path))
    try:
        spec = importlib.util.spec_from_file_location("link", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules["link"] = module
        spec.loader.exec_module(module)
        function = getattr(module, name, None)
        if not callable(function):
            raise AttributeError(f"the file defines no {name}(t, values, state)")
    except BaseException as exc:          # its import is its own code too
        failed(exc)
        return 0
    say({"ready": True})
    state = {}
    for raw in inp:
        msg = json.loads(raw)
        if "state" in msg:
            random.seed(msg.get("seed", 0))
            try:
                import numpy
                numpy.random.seed(msg.get("seed", 0))
            except ImportError:
                pass
            state = msg["state"]
            say({"ok": True})
            continue
        try:
            say({"r": function(msg["t"], msg["v"], state)})
        except BaseException as exc:
            failed(exc)
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
