"""The agent's analysis script, run in a process of its own (the `analysis_script`
tool, docs/sim/script.md).

THIS FILE IS THE CHILD. `script_run.py` starts it:

    python -I script_host.py <the project's .py file>

and they speak one JSON object a line. The parent sends {"args", "seed"}; the script then runs
top to bottom with these names in its scope:

    query(name, **args)        the whole answer of a `measure` or `simulate` query, as data
    variant({P name: value})   the design rebuilt on a copy with those numbers; `.query(...)`
    log(name, value)           kept by the parent the moment it is said
    args                       what the call passed as `args`
    result                     what the script sets this to is the answer's `result`

A call goes out as {"call": "query", "query", "args", "values"} and comes back {"answer"} or
{"raise": words}; `log` as {"log": [name, value]}; the end is {"done": result} or {"error", ...}.

IT IS THE PROJECT'S OWN CODE, run as `controllers/*.py` are: not fenced as a kernel script is,
and this process is not a security boundary. Stdout belongs to the protocol, so what the script
prints goes to stderr, whose end the answer shows."""
import json
import os
import random
import signal
import sys
import threading
import time
import traceback


def _plain(x):
    for attr in ("item", "tolist"):
        f = getattr(x, attr, None)
        if callable(f):
            try:
                return f()
            except Exception:
                pass
    return str(x)


def main(argv):
    path = os.path.abspath(argv[1])
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    inp = os.fdopen(os.dup(0), "r", encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    sys.stdin = open(os.devnull, encoding="utf-8")

    def say(obj):
        out.write(json.dumps(obj, default=_plain) + "\n")
        out.flush()

    def ask(obj):
        say(obj)
        reply = inp.readline()
        if not reply:
            raise SystemExit(0)
        got = json.loads(reply)
        if "raise" in got:
            raise RuntimeError(got["raise"])
        return got["answer"]

    def query(_query, /, **kwargs):
        return ask({"call": "query", "query": _query, "args": kwargs, "values": None})

    class Variant:
        def __init__(self, values):
            self.values = values

        def query(self, _query, /, **kwargs):
            return ask({"call": "query", "query": _query, "args": kwargs, "values": self.values})

    def variant(values=None, /, **more):
        return Variant({**(values or {}), **more})

    def log(name, value):
        say({"log": [str(name), value]})

    if os.name != "nt":
        # it is the head of a group of its own, so the end of the server does not reach it
        def watch(parent=os.getppid()):
            while os.getppid() == parent:
                time.sleep(1.0)
            os.killpg(os.getpgid(0), signal.SIGKILL)

        if os.getpgid(0) == os.getpid():
            threading.Thread(target=watch, daemon=True).start()
    opening = json.loads(inp.readline())
    random.seed(opening["seed"])
    try:
        import numpy
        numpy.random.seed(opening["seed"])
    except ImportError:
        pass
    sys.path.insert(0, os.path.dirname(path))
    os.chdir(os.path.dirname(path))
    scope = {"__name__": "__main__", "__file__": path, "query": query, "variant": variant,
             "log": log, "args": opening["args"], "result": None}
    try:
        with open(path, encoding="utf-8") as fh:
            exec(compile(fh.read(), path, "exec"), scope)
        say({"done": scope.get("result")})
    except SystemExit:
        say({"done": scope.get("result")})
    except BaseException as exc:          # the script's failure is its answer
        line, code = None, ""
        for frame in traceback.extract_tb(exc.__traceback__):
            if os.path.abspath(frame.filename) == path:
                line, code = frame.lineno, (frame.line or "").strip()
        if line is None and isinstance(exc, SyntaxError):
            line, code = exc.lineno, (exc.text or "").strip()
        say({"error": f"{type(exc).__name__}: {exc}", "line": line, "code": code,
             "traceback": traceback.format_exc()[-1500:]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
