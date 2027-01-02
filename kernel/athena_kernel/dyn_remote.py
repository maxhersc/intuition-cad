"""A WORLD WRITTEN IN ANY LANGUAGE (`world: {command: [...]}`, docs/sim/world.md): a program of the project
that is asked for the same four functions a Python world has and uses the same `w`, over its own stdin and
stdout, one JSON object a line.

    engine  -> {"hello": {"parts": [...], "args": {...}, "dt_s": ..., "duration_s": ..., "seed": ...}}
    program -> {"hooks": ["build", "step", ...]}                 those of build, start, step, finish it has
    engine  -> {"hook": "step", "t": 0.01}
    program -> {"do": "at", "args": ["Body"], "with": {...}}     a method of `w`, as often as it likes
    engine  -> {"got": [x, y, z]}        or {"error": "..."}
    program -> {"get": "data.qpos"}  {"set": "gravity", "to": [0, 0, -1.62]}      an attribute of `w`
    program -> {"done": null}                                    the function returns (finish: the results)

Where a method of `w` takes a function (a sensor's `read`), the program gives {"call": "name"}; the engine
then says {"call": "name", "args": [...]} when it is wanted, and the program answers with `do`s and `done`
as for a hook. A camera or an input is given back as {"ref": n}, and {"do": "", "on": n} calls it,
{"do": "distances", "on": n} its method. Large arrays go as `dyn_control.packed` says, both ways.
A line that is not JSON is taken as something it printed."""
import atexit
import json
import os
import subprocess


class Remote:
    def __init__(self, world, command, cwd, packed, unpacked, pipe, stop):
        self.w, self.packed, self.unpacked, self.stop, self.refs = world, packed, unpacked, stop, []
        try:
            self.proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        except OSError as exc:
            raise stop(f"the world's program could not be started ({exc})", {"error": str(exc), "stage": "its start"})
        atexit.register(self.close)             # (however the run ends, its program goes with it)
        self.pipe = pipe(self.proc, loose=world._printed.write)
        self._send({"hello": {"parts": world.parts, "args": world._args, "dt_s": world.dt, "seed": world.seed,
                              "duration_s": world.duration}})
        for name in self._recv().get("hooks") or ():
            setattr(self, str(name), lambda w, name=name: self._run({"hook": name, "t": w.t}))

    def _send(self, row):
        try:
            self.proc.stdin.write((json.dumps(row, default=self._pack) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise self._gone() from None

    def _recv(self):
        try:
            return self.pipe.recv(1e9)          # (a call that never answers is ended by the world's own watch)
        except EOFError:
            raise self._gone() from None

    def _gone(self):
        code = self.proc.poll()
        words = f"the world's program ended by itself (exit code {code}): what it wrote to stderr is in the run's own"
        return self.stop(words, {"error": "the program ended", "exit_code": code})

    def _pack(self, x):
        if hasattr(x, "tolist") and getattr(x, "size", 65) <= 64:
            return x.tolist()
        if hasattr(x, "tobytes"):
            return self.packed(x)
        if hasattr(x, "__dict__") and type(x).__name__ == "SimpleNamespace":
            return vars(x)
        if hasattr(x, "__slots__"):
            return {n: getattr(x, n) for n in x.__slots__}
        self.refs.append(x)
        return {"ref": len(self.refs) - 1}

    def _given(self, x):
        x = self.unpacked(x)
        if isinstance(x, dict) and set(x) == {"call"}:
            return lambda *args: self._run({"call": x["call"], "args": list(args)})
        if isinstance(x, dict) and set(x) == {"ref"}:
            return self.refs[x["ref"]]
        return {k: self._given(v) for k, v in x.items()} if isinstance(x, dict) else x

    def _find(self, path, on=None):
        at = self.w if on is None else self.refs[on]
        for name in [n for n in str(path).split(".") if n]:
            at = at[int(name)] if name.lstrip("-").isdigit() else getattr(at, name)
        return at

    def _run(self, row):
        self._send(row)
        while True:
            got = self._recv()
            if "done" in got:
                return self._given(got["done"])
            if got.get("error"):
                raise RuntimeError(str(got["error"]))
            try:
                if "do" in got:
                    out = self._find(got["do"], got.get("on"))(*[self._given(a) for a in got.get("args") or ()],
                                                               **{k: self._given(v) for k, v in (got.get("with") or {}).items()})
                elif "get" in got:
                    out = self._find(got["get"], got.get("on"))
                elif "set" in got:
                    path, _, name = str(got["set"]).rpartition(".")
                    at, to, out = self._find(path, got.get("on")), self._given(got.get("to")), None
                    try:                        # an array is written into, as `w.data.qpos[:] = ...`
                        getattr(at, name)[...] = to
                    except (TypeError, AttributeError, IndexError):
                        setattr(at, name, to)
                else:
                    raise ValueError("a line is {do}, {get}, {set} or {done}")
                answer = {"got": out}
            except self.stop:
                raise
            except Exception as exc:            # the program's own to deal with
                answer = {"error": f"{type(exc).__name__}: {exc}"}
            self._send(answer)

    def close(self):
        for shut in (self.proc.stdin.close, lambda: self.proc.wait(timeout=2)):
            try:
                shut()
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
