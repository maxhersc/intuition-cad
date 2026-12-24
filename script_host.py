"""The agent's analysis script, run in a process of its own (the `run_code`
tool, docs/sim/script.md).

THIS FILE IS THE CHILD. `script_run.py` starts it:

    python -I script_host.py <the project's .py file>

and they speak one JSON object a line. The parent sends {"args", "seed", "limit"}; the script then
runs top to bottom with these names in its scope:

    query(name, **args)        the whole answer of a `measure` or `simulate` query, as data
    variant({P name: value})   the design rebuilt on a copy with those numbers; `.query(...)`
    log(name, value)           kept by the parent the moment it is said
    args, seed                 what the call passed
    time_left()                seconds before the time limit
    result                     what the script sets this to is the answer's `result`

A call goes out as {"call": "query", "id", "query", "args", "values"} and comes back {"id",
"answer"} or {"id", "raise": words}; any thread of the script may ask, and the answers come in the
order they are ready. `log` goes as {"log": [name, value]}; the end is {"done": result} or {"error",
..., "so_far": result}. At the time limit the parent says {"stop": true}, and `result` as it stands
is the last word.

IT IS THE PROJECT'S OWN CODE, run as `controllers/*.py` are: not fenced as a kernel script is,
and this process is not a security boundary. Stdout belongs to the protocol, so what the script
prints goes to stderr, whose end the answer shows. It runs on the CAD kernel's Python (3.11) too,
so nothing newer is used here."""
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
    if isinstance(x, (set, frozenset)):
        return list(x)
    return str(x)


class Answer(dict):
    """An answer, or a part of one: a dict that says what it does have when asked for a field it
    has not, since one name guessed wrong is otherwise a run to learn each name."""

    def __missing__(self, key):
        have = ", ".join(list(map(str, self))[:60]) or "nothing"
        why = f" ({str(self.get('summary'))[:300]})" if self.get("measured") is False else ""
        raise KeyError(f"no {key!r} in this answer{why}; it has: {have}")


def _keyed(x):
    """*x* with every key a string: JSON takes no tuple or numpy number for one."""
    if isinstance(x, dict):
        return {k if isinstance(k, str) else str(k): _keyed(v) for k, v in x.items()}
    return [_keyed(v) for v in x] if isinstance(x, (list, tuple)) else x


def _text(obj):
    try:
        return json.dumps(obj, default=_plain)
    except (TypeError, ValueError):
        return json.dumps(_keyed(obj), default=_plain)


def main(argv):
    began = time.monotonic()
    path = os.path.abspath(argv[1])
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    inp = os.fdopen(os.dup(0), "r", encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    sys.stdin = open(os.devnull, encoding="utf-8")
    saying, waiting, last = threading.Lock(), {}, threading.Event()
    scope = {}

    def say(obj):
        text = _text(obj)
        with saying:
            if not last.is_set():
                out.write(text + "\n")
                out.flush()

    def end(obj):
        """The last word: nothing is said after it."""
        text = _text(obj)
        with saying:
            if not last.is_set():
                last.set()
                out.write(text + "\n")
                out.flush()

    def listen():
        for line in inp:
            got = json.loads(line, object_hook=Answer)
            if got.get("stop"):
                for _ in range(20):         # another thread may be changing it
                    try:
                        end({"done": scope.get("result")})
                        return
                    except Exception:
                        time.sleep(0.05)
                return
            box = waiting.pop(got.get("id"), None)
            if box is not None:
                box["got"] = got
                box["ready"].set()
        for box in list(waiting.values()):          # the server is gone
            box["ready"].set()

    def ask(query, given, values):
        box = {"ready": threading.Event()}
        ident = id(box)
        waiting[ident] = box
        try:
            say({"call": "query", "id": ident, "query": query, "args": given, "values": values})
        except BaseException:
            waiting.pop(ident, None)
            raise
        box["ready"].wait()
        got = box.get("got")
        if got is None:
            raise SystemExit(0)
        if "raise" in got:
            raise RuntimeError(got["raise"])
        return got["answer"]

    def query(_query, /, **kwargs):
        return ask(_query, kwargs, None)

    class Variant:
        def __init__(self, values):
            self.values = values

        def query(self, _query, /, **kwargs):
            return ask(_query, kwargs, self.values)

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
    limit = opening.get("limit")
    random.seed(opening["seed"])
    try:
        import numpy
        numpy.random.seed(opening["seed"])
    except ImportError:
        pass
    sys.path.insert(0, os.path.dirname(path))
    os.chdir(os.path.dirname(path))
    scope.update({"__name__": "__main__", "__file__": path, "query": query, "variant": variant,
                  "log": log, "args": opening["args"], "seed": opening["seed"], "result": None,
                  "time_left": lambda: float("inf") if limit is None else limit - (time.monotonic() - began)})
    threading.Thread(target=listen, daemon=True).start()
    try:
        with open(path, encoding="utf-8") as fh:
            exec(compile(fh.read(), path, "exec"), scope)
        end({"done": scope.get("result")})
    except SystemExit:
        end({"done": scope.get("result")})
    except BaseException as exc:          # the script's failure is its answer
        line, code = None, ""
        for frame in traceback.extract_tb(exc.__traceback__):
            if os.path.abspath(frame.filename) == path:
                line, code = frame.lineno, (frame.line or "").strip()
        if line is None and isinstance(exc, SyntaxError):
            line, code = exc.lineno, (exc.text or "").strip()
        said = {"error": f"{type(exc).__name__}: {exc}", "line": line, "code": code,
                "traceback": traceback.format_exc()[-1500:]}
        try:
            end({**said, "so_far": scope.get("result")})
        except Exception:
            end(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
