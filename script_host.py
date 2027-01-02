"""The agent's analysis script, run in a process of its own (the `run_code`
tool, docs/sim/script.md).

THIS FILE IS THE CHILD. `script_run.py` starts it:

    python -I script_host.py <the project's .py file>

and they speak one JSON object a line. The parent sends {"args", "seed"}; the script then runs
top to bottom with these names in its scope:

    query(name, **args)        the whole answer of a `measure` or `simulate` query, as data
    variant({P name: value})   the design rebuilt on a copy with those numbers; `.query(...)`
    log(name, value)           kept by the parent the moment it is said
    design(**motion args)      the design to build a simulation of your own on: `.parts`, `.bodies`,
                               `.joints`, `.links` (masses, centres, inertias, axes, mesh files),
                               `.spec()` a MuJoCo MjSpec of it, `.poses(model, data)`
    show(frames, ...)          what you worked out, for the person to watch on the design page
    check(name, ok, says,      what the script was for: True, False, or None when it could not be told.
          despite)             A requirement of kind `run` is judged on these
    file(name)                 the path of a file of the project, wherever this runs
    args                       what the call passed as `args`
    result                     what the script sets this to is the answer's `result`

A call goes out as {"call": "query", "query", "args", "values"} and comes back {"answer"} or
{"raise": words}; `log` as {"log": [name, value]}, `show` as {"show": {...}} and `check` as {"check": {...}}; the end is {"done": result} or {"error", ...}.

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


class Model:
    """The design as the dynamics have it, and no simulation of it."""

    def __init__(self, got):
        self.request, self._engine = got["request"], got["engine"]
        export = self.request["export"]
        self.export = export
        self.parts = {p["name"]: p for p in export["parts"]}
        self.bodies, self.joints = export["bodies"], {j["name"]: j for j in export["joints"]}
        self.links = export.get("links", [])

    def spec(self):
        """A `mujoco.MjSpec` of it: add to it, then `.compile()`. SI units, Z up, a table at z = 0."""
        import importlib.util
        at = importlib.util.spec_from_file_location("athena_dyn_engine", self._engine)
        engine = importlib.util.module_from_spec(at)
        sys.modules["athena_dyn_engine"] = engine
        at.loader.exec_module(engine)
        return engine.spec_of(self.request)

    def poses(self, model, data):
        """{part: [x, y, z (mm), w, x, y, z]} now, as a frame of `show` takes it."""
        return {p: [float(v) * 1e3 for v in data.body(p).xpos] + [float(v) for v in data.body(p).xquat]
                for p in self.parts}


def _follow():
    """Say which files this process reads (`files_read.py`)."""
    import importlib.util
    at = importlib.util.spec_from_file_location("athena_files_read", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "kernel", "athena_kernel", "files_read.py"))
    module = importlib.util.module_from_spec(at)
    at.loader.exec_module(module)
    module.follow()
    return module.note


def _listed(v):
    return v if isinstance(v, (int, float)) else [float(x) for x in v]


def shown(frames, things, checks, follow, title):
    """`show`'s picture, checked here so that what is wrong has the script's own line."""
    frames = [dict(f) for f in frames]
    if not frames or not all(isinstance(f.get("t"), (int, float)) for f in frames):
        raise ValueError("show: `frames` is [{t (s), parts {part or body: pose}, things {name: pose}, "
                         "values {name: number}, colours {name: [r, g, b]}, "
                         "scales {thing: k}}, ...], one or more, each with its `t`")
    if any(b["t"] <= a["t"] for a, b in zip(frames, frames[1:])):
        raise ValueError("show: each frame's `t` is later than the last one's")
    moved = {w: list(frames[0].get(w) or {}) for w in ("parts", "things", "colours", "scales")}
    for i, f in enumerate(frames):
        for w, names in moved.items():
            if set(f.get(w) or {}) != set(names):
                raise ValueError(f"show: frame {i} has not the same `{w}` as the first")
            if w == "colours" and any(len(p) != 3 for p in (f.get(w) or {}).values()):
                raise ValueError("show: a colour in `colours` is [r, g, b], each 0 to 1")
            if w in ("parts", "things") and any(len(p) != 7 for p in (f.get(w) or {}).values()):
                raise ValueError(f"show: a pose in `{w}` is [x, y, z (mm), w, x, y, z]")
    sizes = {"plane": 2, "sphere": 1, "capsule": 2, "cylinder": 2, "box": 3, "ellipsoid": 3}
    drawn = []
    for thing in things:
        shape, name = thing.get("shape"), str(thing.get("name") or "")
        if shape != "mesh" and len(thing.get("size") or ()) < sizes.get(shape, 99):
            raise ValueError(f"show: thing {name!r} has a `shape` ({', '.join(sizes)}, with `size` in mm "
                             f"as MuJoCo's: half-lengths and radii; or mesh, with v and f)")
        row = {"name": name, "shape": shape, "size": list(thing.get("size") or []),
               "colour": (list(thing.get("colour") or [0.6, 0.6, 0.62]) + [1])[:4],
               "at": list(thing.get("at") or [0, 0, 0, 1, 0, 0, 0])}
        if shape == "mesh":
            row.update(v=list(thing["v"]), f=list(thing["f"]))
        if name in moved["things"]:
            row["on"] = {"thing": name}
        drawn.append(row)
    values = {}
    for f in frames:
        for name, v in (f.get("values") or {}).items():
            values.setdefault(str(name), []).append([f["t"], v])
    words = {True: "PASS", False: "FAIL", None: "NOT MEASURED"}
    return {"title": str(title), "follow": follow, "things": drawn, "logs": values, "traces": {}, "inputs": [],
            "checks": [{"name": str(c["name"]), "says": str(c.get("says") or ""),
                        "verdict": words[None if c.get("ok") is None else bool(c["ok"])]} for c in checks],
            "frames": {"t_s": [f["t"] for f in frames],
                       **{w: {n: [_listed(f[w][n]) for f in frames] for n in names} for w, names in moved.items()}}}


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

    def design(**kwargs):
        beside = {k: kwargs.pop(k) for k in ("designs",) if k in kwargs}    # others of the project, placed
        got = query("motion", **kwargs, world={"prepare": True, **beside})
        if not got.get("request"):
            raise RuntimeError(got.get("summary") or "the design has no dynamics to give")
        return Model(got)

    def show(frames, things=(), checks=(), follow=None, title="a simulation of the project's own"):
        say({"show": shown(frames, things, checks, follow, title)})

    def check(name, ok, says="", despite=""):
        say({"check": {"name": str(name), "ok": None if ok is None else bool(ok), "says": str(says),
                       "despite": str(despite)}})

    def file(name):
        path = os.path.join(opening["project"], os.path.expanduser(str(name)))
        if os.path.isfile(path):
            note(path)                            # (a library's own code may be what opens it)
        return path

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
    note = _follow()
    scope = {"__name__": "__main__", "__file__": path, "query": query, "variant": variant, "design": design, "show": show,
             "check": check, "file": file, "log": log, "args": opening["args"], "result": None}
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
