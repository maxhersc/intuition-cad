"""A WORLD: a project's own Python file that says what is around a design while the
dynamics engine runs it, what the design senses there, and what counts as working
(`docs/sim/world.md`).

THIS RUNS IN THE ENGINE'S PROCESS (`dyn_engine.py`), on the very model MuJoCo is
stepping, and nothing here is a list of environments or sensors. The file defines
any of four functions, each given the `World` below as `w`:

    build(w)    once, before the model is compiled. `w.spec` is the `mujoco.MjSpec`
                that already holds the design: whatever MuJoCo can model is added to it
    start(w)    once at t = 0, after the design has settled. `w.model`, `w.data`
    step(w)     before every physics step: forces, things that move, what is logged
    finish(w)   once at the end: the checks, and a dict of results

and registers sensors (any function of the world's state) and inputs (what a person
or a script moves). The CONTROLLER IS ANOTHER PROCESS: it is sent what the sensors
delivered and nothing else, so it cannot read the truth this file can.

Units here are MuJoCo's (m, kg, s, rad, N), because the objects are MuJoCo's own;
arguments that name a point of the design end in `_mm` and are the design's own
as-built coordinates.

It is the project's code, unfenced, as a controller is.
"""
import bisect
import contextlib
import importlib.util
import io
import json
import math
import os
import sys
import threading
import time
import traceback
import types


def _beside(name):
    """A module of this folder, by its path: the engine's process knows no package."""
    key = f"athena_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            key, os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py"))
        sys.modules[key] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[key])
    return sys.modules[key]


ds, files_read = _beside("dyn_scene"), _beside("files_read")

#: What a run keeps and how long it waits, each a default that `world: {limits: {...}}` changes, either
#: way and with no most.
LIMITS = {
    "call_s": 20.0,             # one call into the file, before the run is ended there
    "build_s": 120.0,           # importing it, and `build`
    "drive_s": 300.0,           # one drive of a person on the page
    "frames_hz": 30.0,          # poses kept a second for the page,
    "frames": 1800,             # and the most kept: a longer run keeps fewer a second
    "trace_numbers": 200000,    # numbers kept of each log and each sensor: past it, every 2nd, 4th, ...
    "shape_numbers": 1000000,   # numbers of one shape sent to the page
    "picture_px": 2048,         # a side of a picture sent to the page
    "film_hz": 10.0,            # pictures a second kept of what each camera saw, for the page,
    "film": 600,                # the most kept of each,
    "film_px": 320,             # and how wide
}
#: How many numbers of a reading are shown beside the run, and how much of what was printed is in the
#: answer itself. All of both are in the series.
SHOWN = 8
PRINTED_CHARS = 4000
HOOKS = ("build", "start", "step", "finish")


class WorldStop(Exception):
    """The world ended the run: an error in it, or its own `w.stop(why)`."""

    def __init__(self, why, error=None):
        super().__init__(why)
        self.why, self.error = why, error


class Hit:
    """What a ray met: `distance` (m), `point`, `normal`, `name`, `colour` (r, g, b in 0..1)
    and `brightness` (the mean of the colour)."""
    __slots__ = ("distance", "point", "normal", "name", "colour", "brightness")

    def __repr__(self):
        return f"Hit({self.name!r}, {self.distance:.4g} m)"


def _plain(v, arrays=False):
    """*v* as JSON can carry it (numpy arrays and numbers as lists and numbers). *arrays*: a large one
    stays an array, to be sent packed (`dyn_control.packed`)."""
    if arrays and getattr(v, "size", 0) > 64 and hasattr(v, "tobytes"):
        return v.copy()
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, dict):
        return {str(k): _plain(x, arrays) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x, arrays) for x in v]
    raise TypeError(f"a {type(v).__name__} is not a number, a text, or a list or dict of them")


def _kept(v):
    """A reading as the run keeps it: a large array as what it was, not its numbers."""
    if hasattr(v, "tobytes"):
        return f"array {'x'.join(map(str, v.shape))} {v.dtype.name}, mean {float(v.mean()):.4g}"
    if isinstance(v, dict):
        return {k: _kept(x) for k, x in v.items()}
    return [_kept(x) for x in v] if isinstance(v, list) else v


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _r(v, places=6):
    if isinstance(v, float):
        return round(v, places) + 0.0 if math.isfinite(v) else None
    if isinstance(v, list):
        return [_r(x, places) for x in v]
    return v


def _count(v):
    """How many numbers (or texts) a kept value is."""
    if isinstance(v, dict):
        v = list(v.values())
    return sum(map(_count, v)) if isinstance(v, list) else 1


def _small(v):
    return _number(v) or isinstance(v, str) or (isinstance(v, list) and len(v) <= SHOWN and all(map(_number, v)))


class _Trace:
    """[[t, value], ...] kept to *room* numbers: past it every 2nd is kept, then every 4th, and the
    last always. `every` says how many it is now."""

    def __init__(self, room):
        self.room, self.kept, self.every, self.seen, self.numbers, self.last = room, [], 1, 0, 0, None

    def add(self, t, value):
        if self.last and self.last[0] == t:
            self.last[1] = value                # (the kept row, when it was kept)
            return
        self.last = [t, value]
        if self.seen % self.every == 0:
            self.kept.append(self.last)
            self.numbers += _count(value)
            while self.numbers > self.room and len(self.kept) > 2:
                self.kept = self.kept[::2]
                self.every *= 2
                self.numbers = sum(_count(v) for _, v in self.kept)
        self.seen += 1

    def rows(self):
        return self.kept + ([self.last] if self.last and self.last is not self.kept[-1] else [])


class _Sensor:
    def __init__(self, name, read, period, delay, unit, about, every, room):
        self.name, self.read, self.period, self.delay = name, read, period, delay
        self.unit, self.about, self.every = unit, about, every
        self.waiting, self.value, self.late = [], [] if every else None, [None, None]
        self.taken, self.missed, self.low, self.high, self.first = 0, 0, None, None, None
        self.trace = _Trace(room)


class _Input:
    """What a person moves while they drive, and a script or a recording otherwise. Call it
    for its value now."""

    def __init__(self, name, rest, low, high, keys, pad, script, unit):
        self.name, self.rest, self.low, self.high = name, rest, low, high
        self.keys, self.pad, self.script, self.unit = keys, pad, script, unit
        self.value, self.source, self.trace = rest, "rest", []

    def __call__(self):
        return self.value

    def __float__(self):
        return float(self.value)


def _held(points, t, rest):
    """The value of [[t, v], ...] at *t*, each held until the next."""
    value = rest
    for when, v in points:
        if when > t + 1e-9:
            break
        value = v
    return value


_NOTHING = type("Nothing", (), {"__repr__": lambda self: "w.nothing"})()


class World:
    """`w`: the run as the world's file sees it."""

    def __init__(self, given, export, run, live=None):
        import numpy as np
        self._np = np
        self._given, self._export, self._live = given, export, live
        self.live = live is not None           # a person is driving, in real time
        self.seed = int(given.get("seed") or 0)
        self.rng = np.random.default_rng(self.seed)
        self.dt = float(run["dt_s"])
        self.duration = float(run["duration_s"])
        self.settle = True                     # False: start where placed, without settling first
        self.t = 0.0
        self.spec = self.model = self.data = None
        self.parts = [p["name"] for p in export["parts"]]
        self._args, self._arg_read = dict(given.get("args") or {}), {}
        self._sensors, self._inputs, self._commands, self._read_commands = {}, {}, {}, set()
        self._cameras, self._films, self._seeing, self._skybox = {}, {}, None, None
        self._design_of = run.get("design_of") or {}
        self.designs = sorted({d for d in self._design_of.values() if d})    # the others, by name
        self._where_placed = run.get("placed") or {}
        self._values, self._talk = {}, None    # what other simulations say, and who to ask (`ask`)
        self._logs, self._checks, self._notes, self._placed = {}, {}, [], {}
        self.limits = {**LIMITS, **(given.get("limits") or {})}
        self.nothing = _NOTHING
        self._entered = None
        self._printed = io.StringIO()
        self._frames = {"t_s": [], "parts": {}, "things": {}}
        self._still = None
        self._contacts, self._ids, self.ended, self._module = {}, {}, None, None
        self._sky, self._skins, self._jump, self._bases = None, {}, 0.0, None
        self._told = None
        self._seen_rgba, self._tinted, self._left = None, {}, []
        self._gravity = None                   # [as the run began, as it is now]
        self._ray_groups = np.array([1, 0, 1, 1, 1, 1], dtype=np.uint8)   # (the design is group 1)

    # ── running the file ────────────────────────────────────────────────────

    def load(self):
        path, here = self._given.get("path"), self._here
        if here not in sys.path:
            sys.path.append(here)              # a world may share code with the one beside it
        import random
        random.seed(self.seed)
        self._np.random.seed(self.seed % 2 ** 32)

        def bring():
            if self._given.get("command"):      # a program of its own, in whatever language
                control, host = _beside("dyn_control"), _beside("controller_host")
                return _beside("dyn_remote").Remote(self, self._given["command"], here, control.packed,
                                                    host.unpacked, control._Pipe, WorldStop)
            if not path:                        # only the project's designs, each where it was put
                return types.SimpleNamespace()
            if not path.endswith(".py"):        # a scene some program made: all of it is what is around
                return types.SimpleNamespace(build=lambda w: w.add(path, name="world"))
            with open(path, encoding="utf-8") as fh:
                code = compile(fh.read(), path, "exec")
            spec = importlib.util.spec_from_loader("world_file", loader=None)
            module = importlib.util.module_from_spec(spec)
            module.__file__ = path
            exec(code, module.__dict__)
            return module
        self._module = self._enter("its import", bring, limit=self.limits["build_s"])
        self.hooks = [h for h in HOOKS if callable(getattr(self._module, h, None))]

    def _hook(self, name, limit=None):
        if name not in self.hooks:
            return None
        return self._enter(f"{name}()", getattr(self._module, name), self, limit=limit)

    def _enter(self, what, fn, *args, limit=None):
        """Call into the file. What it raises ends the run naming its line; a call that never
        returns is ended by the watch (`watch`)."""
        outside = self._entered
        self._entered = (what, time.monotonic() + float(limit or self.limits["call_s"]), threading.get_ident())
        out, sys.stdout = sys.stdout, self._printed
        try:
            with contextlib.chdir(self._here):      # a path it opens is from its own folder; the engine's files are not
                return fn(*args)
        except WorldStop:
            raise
        except BaseException as exc:           # the project's code: anything can come out of it
            raise WorldStop(*self._said(what, exc)) from None
        finally:
            sys.stdout = out
            self._entered = outside

    def _where(self, frames):
        """The deepest line of the world's own file (or one beside it) in a stack."""
        here = os.path.join(os.path.abspath(self._here), "")
        mine = [f for f in frames if os.path.abspath(f.filename).startswith(here) and "site-packages" not in f.filename]
        return (mine or [None])[-1]

    def _said(self, what, exc):
        at = self._where(traceback.extract_tb(exc.__traceback__))
        error = {"error": f"{type(exc).__name__}: {exc}", "stage": what, "t_s": round(self.t, 6),
                 "traceback": traceback.format_exc()[-2500:]}
        if isinstance(exc, SyntaxError):
            error.update(line=exc.lineno, code=(exc.text or "").strip())
        elif at:
            error.update(line=at.lineno, code=at.line)
            name = os.path.basename(at.filename)
            if name != os.path.basename(self._given.get("path") or ""):
                error["in_file"] = name
        where = f" at line {error['line']} ({error.get('code')})" if error.get("line") else ""
        return f"the world raised {error['error']}{where} in {what}", error

    def watch(self, give_up):
        """Watch, in a thread, for a call that never returns: *give_up*(why, error) then."""
        def look():
            while True:
                time.sleep(0.25)
                now = self._entered
                if now and time.monotonic() > now[1]:
                    frame = sys._current_frames().get(now[2])
                    at = self._where(traceback.extract_stack(frame)) if frame else None
                    error = {"error": "it did not return", "stage": now[0], "hung": True,
                             "t_s": round(self.t, 6)}
                    if at:
                        error.update(line=at.lineno, code=at.line)
                    give_up(f"the world's {now[0]} did not return in time: it was stopped at line "
                            f"{error.get('line')} ({error.get('code')})", error)
                    return
        threading.Thread(target=look, daemon=True).start()

    # ── what the file is given: the surroundings ────────────────────────────

    def arg(self, name, default=None):
        """An argument of the call (`world: {args: {...}}`), else *default*. What was used is in
        the answer."""
        self._arg_read[name] = self._args.get(name, default)
        return self._arg_read[name]

    def file(self, name):
        """The path of a file of the project, found beside this one and then from the project's folder:
        a picture, a mesh, recorded data, a trained model. Code that opens files itself needs nothing
        of this, but what a library's own C code opens is only known to have been read if it is named
        here (a result is measured again when what it read has changed)."""
        tried = [os.path.join(at, str(name)) for at in (self._here, self._given.get("project")) if at]
        for path in tried:
            if os.path.exists(path):
                files_read.note(path, "listed" if os.path.isdir(path) else "read")
                return path
        raise FileNotFoundError(f"there is no {name!r} beside the world or in the project (looked for "
                                f"{' and '.join(tried)})")

    def body(self, part):
        """The `MjsBody` of a part of the design, to add a site, a camera or a geom to (its frame
        is the design's as-built one, in m). In `build`."""
        found = self.spec.body(part) if self.spec is not None else None
        if found is None:
            raise ValueError(f"the design has no part {part!r}; its parts are {self.parts}")
        return found

    def geoms(self, part):
        """The `MjsGeom`s a part collides as (convex hulls of its bodies), to change their
        friction or switch them off. In `build`."""
        return list(self.body(part).geoms)

    def grip(self, a, b, mu, spin=0.005, roll=0.0001, **more):
        """The friction between two things, each a part of the design or the name of a geom: an
        explicit MuJoCo contact pair, which overrides what either has alone. *more* goes to
        `spec.add_pair` (`solref`, `solimp`, `condim`, ...). In `build`."""
        def names(x):
            if x in self.parts:
                return [g for g in self.geoms(x) if int(g.contype) or int(g.conaffinity)]
            g = self.spec.geom(x)
            if g is None:
                raise ValueError(f"{x!r} is neither a part ({self.parts}) nor the name of a geom")
            return [g]
        for ga in names(a):
            for gb in names(b):
                for g in (ga, gb):
                    if not g.name:
                        g.name = f"geom{len(self.spec.geoms)}_{id(g) % 10 ** 6}"
                given = {"condim": 6 if roll else 4,
                         "solref": [max(10 * self.dt, 2 * self.dt), 1.0], **more}
                self.spec.add_pair(geomname1=ga.name, geomname2=gb.name,
                                   friction=[mu, mu, spin, roll, roll], **given)

    def place(self, at_mm=(0, 0, 0), yaw_deg=0.0, turn=None, design=""):
        """Move the design by *at_mm* and turn it by *yaw_deg* about Z through the origin it was built
        round (or by *turn*, a quaternion w, x, y, z), from where it is. Said in `build`, it settles
        there; later, it goes on from there with its speed. *design*: another of the world's designs."""
        if design and design not in self.designs:
            raise ValueError(f"there is no other design {design!r} here; there are {self.designs}")
        h = math.radians(yaw_deg) / 2
        self._placed[design] = ([float(x) * 1e-3 for x in at_mm],
                        [float(x) for x in ((math.cos(h), 0.0, 0.0, math.sin(h)) if turn is None else turn)])
        if self._bases is not None:
            import mujoco
            before = self.model.body_mass @ self.data.xipos
            self.put(self._bases)
            mujoco.mj_forward(self.model, self.data)
            self._jump -= float(self.gravity @ (self.model.body_mass @ self.data.xipos - before))

    @property
    def gravity(self):
        """Gravity, m/s2, a vector in world axes: read it, or set it, in any hook and as often as
        wanted, to a vector or to a number (straight down). 9.80665 down unless the call said."""
        return self._np.array(self.spec.option.gravity if self.model is None else self.model.opt.gravity)

    @gravity.setter
    def gravity(self, g):
        np = self._np
        g = np.array([0.0, 0.0, -float(g)]) if np.ndim(g) == 0 else np.asarray(g, dtype=float).reshape(3)
        if not np.all(np.isfinite(g)):
            raise ValueError("w.gravity is a number (m/s2, down) or [x, y, z]")
        if self.model is None:
            self.spec.option.gravity = g
            return
        if self.data is not None:              # what the change does to the energy is no error of the step
            self._jump -= float((g - self.gravity) @ (self.model.body_mass @ self.data.xipos))
        self.model.opt.gravity[:] = g
        if self._gravity:
            self._gravity[1] = g.tolist()

    def surface(self, thing, size_m=None, exact=True):
        """The outside of a part, or of a body the world added, as facets where they are now: `points`
        (their middles, m, world), `normals` (outward), `areas` (m2) and `velocities` (m/s). What acts
        on a skin is made of these and `push`: wind, water, light, suction, rain. *exact*: a part's own
        surface, as the design is drawn; False, the convex shapes it collides as, which `rays` see too.
        Facets longer than *size_m* are cut. They are the same facets, in the same order, each time."""
        np, b = self._np, self._id(thing)
        key = b, size_m, bool(exact) and self._body_name(b) in self._design_bodies
        if key not in self._skins:
            t = self._facets(*key[::2])
            t = t if size_m is None else ds.finer(np, t, float(size_m))
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) / 2
            a = np.linalg.norm(n, axis=1)
            t, n, a = t[a > 1e-14], n[a > 1e-14], a[a > 1e-14]
            self._skins[key] = t.mean(axis=1), n / a[:, None], a
        middle, normal, area = self._skins[key]
        rot = self.data.xmat[b].reshape(3, 3)
        (v, spin), arm = self.velocity(thing), middle @ rot.T
        return types.SimpleNamespace(points=arm + self.data.xpos[b], normals=normal @ rot.T, areas=area.copy(),
                                     velocities=v + np.cross(spin, arm))

    def _facets(self, b, exact):
        """Triangles of body *b* in its own axes, m."""
        import mujoco
        np, m, out = self._np, self.model, [self._np.zeros((0, 3, 3))]
        if exact:
            name = self._body_name(b)
            mine = next((p["bodies"] for p in self._export["parts"] if p["name"] == name),
                        [name.split(":", 1)[-1]])
            for body in mine:
                with open(os.path.join(self._export["folder"], self._export["bodies"][body]["mesh"]),
                          encoding="utf-8") as fh:
                    got = json.load(fh)
                out.append(np.array(got["v"], dtype=float).reshape(-1, 3)[
                    np.array(got["f"], dtype=int).reshape(-1, 3)] * 1e-3)
            return np.concatenate(out)
        mine = [g for g in range(m.ngeom) if int(m.geom_bodyid[g]) == b]
        for g in [g for g in mine if m.geom_contype[g] or m.geom_conaffinity[g]] or mine:
            turn = np.zeros(9)
            mujoco.mju_quat2Mat(turn, m.geom_quat[g])
            out.append(self._look.outside(g) @ turn.reshape(3, 3).T + m.geom_pos[g])
        return np.concatenate(out)

    @property
    def sky(self):
        """What is beyond everything, to cameras and on the page: None, or a picture of all that is
        round (360 by 180 degrees, its middle towards +X, its top row straight up). Set it to such an
        array, to a colour [r, g, b], or to a function of directions [n, 3] giving a colour each, in any
        hook before the run. A skybox texture in `w.spec` is read if this is not set."""
        return self._sky

    @sky.setter
    def sky(self, given):
        np = self._np
        if callable(given):
            cols = max(2, int(self.limits["picture_px"]))
            rows = cols // 2
            up, round_ = np.meshgrid((0.5 - (np.arange(rows) + 0.5) / rows) * np.pi,
                                     (0.5 - (np.arange(cols) + 0.5) / cols) * 2 * np.pi, indexing="ij")
            way = np.stack([np.cos(up) * np.cos(round_), np.cos(up) * np.sin(round_), np.sin(up)], axis=2)
            given = np.asarray(given(way.reshape(-1, 3)), dtype=float).reshape(rows, cols, -1)
        self._sky = None if given is None else ds.pixels(np, given)

    @property
    def _here(self):
        if not self._given.get("path"):
            return self._given.get("project") or os.getcwd()
        return os.path.dirname(os.path.abspath(self._given["path"]))

    def add(self, source, name=None, at=(0, 0, 0), yaw_deg=0.0, turn=None, scale=1.0, up=None, moves=False,
            solid=True, mass=None, density=None, colour=None):
        """Put a thing in the world from a file (found as `file` finds one): a shape, `.glb`, `.gltf`, `.obj`,
        `.stl`, `.ply`, with its pictures; or a whole MuJoCo scene or a robot, `.xml` or `.urdf`, or such XML
        as text, whose names are then behind *name* and a slash. Or from arrays: {"v": [n, 3], "f": [m, 3],
        "uv", "picture", "colour"}, or a list of those. Gives the name of its body.

        *at* (m), *yaw_deg* or *turn* (w, x, y, z), *scale* (a number or three: the file's unit to m), *up*
        ("z", or "y" as glTF has it). *moves*: False, it stands; True, it falls and is pushed; "by hand", it
        goes where `move` puts it. *solid*: True, each separate piece of it collides as itself, split into
        convex parts where it is hollow; "hull", each as its hull; False, it is only seen. *mass* (kg) or
        *density* (kg/m3; water's if neither is said). Anything MuJoCo has can also be added to `spec`."""
        mj, np, da = _mj(), self._np, _beside("dyn_assets")
        if self.model is not None:
            raise RuntimeError("`add` is for `build`: afterwards, `move` a thing that was added \"by hand\"")
        name = name or (os.path.splitext(os.path.basename(source))[0] if isinstance(source, str)
                        and not source.lstrip().startswith("<") else f"thing{len(self.spec.bodies)}")
        q = turn if turn is not None else (math.cos(math.radians(yaw_deg) / 2), 0, 0, math.sin(math.radians(yaw_deg) / 2))
        world = self.spec.worldbody
        text = isinstance(source, str) and source.lstrip().startswith("<")
        path = None if text or not isinstance(source, str) else self.file(source)
        if text or (path and path.lower().endswith((".xml", ".mjcf", ".urdf"))):
            child = mj.MjSpec.from_string(source) if text else mj.MjSpec.from_file(path)
            for key in list(child.keys):
                child.delete(key)
            if moves is True:
                for b in child.worldbody.bodies:
                    if not b.joints:
                        b.add_freejoint()
            self.spec.attach(child, prefix=f"{name}/", frame=world.add_frame(pos=list(at), quat=list(q)))
            return name
        if path:
            pieces = da.read(np, path, self.note)
            up = up or ("y" if path.lower().endswith((".glb", ".gltf")) else "z")
        else:
            pieces = [da.piece(np, p["v"], p["f"], p.get("uv"), None if p.get("picture") is None else
                               ds.pixels(np, p["picture"]), p.get("colour"))
                      for p in (source if isinstance(source, (list, tuple)) else [source])]
        body = world.add_body(name=name, pos=list(at), quat=list(q), mocap=moves == "by hand")
        if moves is True:
            body.add_freejoint()
        every_v, every_f = [], []
        for n, p in enumerate(pieces):
            v = p["v"] * np.asarray(scale, dtype=float)
            if up == "y":
                v = np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])
            every_f.append(p["f"] + sum(map(len, every_v)))
            every_v.append(v)
            part = f"{name}|{n}|drawn"
            tint = [float(x) for x in [*(p["colour"] if colour is None else colour), 1.0][:4]]
            look = {"rgba": tint}
            if p["picture"] is not None and p["uv"] is not None:
                h, w = p["picture"].shape[:2]
                self.spec.add_texture(name=part, type=mj.mjtTexture.mjTEXTURE_2D, width=w, height=h,
                                      nchannel=3).data = p["picture"].tobytes()
                paper = self.spec.add_material(name=part, rgba=tint)
                paper.textures[mj.mjtTextureRole.mjTEXROLE_RGB] = part
                look["material"] = part
            self._mesh(part, v, p["f"], _beside("dyn_camera").creased(np, v, p["f"]), p["uv"] if "material" in look else None)
            body.add_geom(type=mj.mjtGeom.mjGEOM_MESH, meshname=part, contype=0, conaffinity=0,
                          **({"mass": 0} if solid or moves is not True else {"density": density or 1000.0}), **look)
        if solid:
            hulls = self._hulls(name, np.concatenate(every_v), np.concatenate(every_f), solid == "hull")
            heavy = density or 1000.0
            if mass is not None:
                heavy = mass / max(sum(h[1] for h in hulls), 1e-12)
            elif moves is True and density is None:
                self.note(f"{name} states no mass or density: it was taken to be as dense as water")
            for n, (points, _) in enumerate(hulls):
                part = f"{name}|{n}|hull"
                self.spec.add_mesh(name=part, inertia=mj.mjtMeshInertia.mjMESH_INERTIA_CONVEX).uservert = \
                    points.astype(np.float32).reshape(-1)
                body.add_geom(type=mj.mjtGeom.mjGEOM_MESH, meshname=part, rgba=[0, 0, 0, 0], density=heavy)
        return name

    def _hulls(self, name, v, f, hull_only):
        """[(points, volume)] a shape collides as, each piece of it apart."""
        import tempfile
        np, da, engine, out = self._np, _beside("dyn_assets"), _beside("dyn_engine"), []
        every = da.lumps(np, v, f)
        every.sort(key=lambda p: -float(np.prod(np.maximum(np.ptp(p[0], axis=0), 1e-4))))
        if len(every) > 400:
            self.note(f"{name} is {len(every)} separate pieces: the 400 largest collide, the rest are only seen")
            every = every[:400]
        for points, faces in every:
            middle = points.mean(axis=0)
            _, size, axes = np.linalg.svd(points - middle, full_matrices=False)
            flat = np.ptp((points - middle) @ axes[2])
            if flat < 1e-4:                     # a sheet has no inside: it is given a little, behind its face
                t = points[faces]
                n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]).sum(axis=0)
                n = axes[2] * (1 if n @ axes[2] >= 0 else -1)
                out.append((np.concatenate([points, points - 0.005 * n]), 0.0))
                continue
            volume = max(da.volume(np, points, faces), 1e-12)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
                json.dump({"v": (points * 1e3).reshape(-1).tolist(), "f": faces.reshape(-1).tolist()}, fh)
            try:
                got, how = engine.collision_pieces(name, {"mesh": fh.name, "volume_mm3": volume * 1e9},
                                                   self._export["folder"], hull_only=hull_only)
            finally:
                os.unlink(fh.name)
            if how.get("note") and not hull_only:
                self.note(f"{name}: {how['note']}")
            for p in got:
                p = np.array(p, dtype=float).reshape(-1, 3) * 1e-3
                out.append((p, engine._hull_volume_mm3((p * 1e3).reshape(-1)) * 1e-9))
        return out

    def move(self, name, at=None, yaw_deg=None, turn=None):
        """Put a thing added with `moves="by hand"` (or any mocap body of `spec`) somewhere, in `start` or
        `step`: what it touches is pushed, and nothing pushes it."""
        i = int(self.model.body_mocapid[self._id(name)])
        if i < 0:
            raise ValueError(f"{name!r} is not moved by hand: add it with moves=\"by hand\"")
        if at is not None:
            self.data.mocap_pos[i] = at
        if turn is not None or yaw_deg is not None:
            h = math.radians(yaw_deg or 0.0) / 2
            self.data.mocap_quat[i] = turn if turn is not None else (math.cos(h), 0, 0, math.sin(h))

    def camera(self, name, on=None, at_mm=(0, 0, 0), forward=(1, 0, 0), up=(0, 0, 1), fov_deg=60.0, width=320,
               height=240, film=True):
        """A camera (`dyn_camera.Camera`) fixed to a part or a body *on* at *at_mm* (its own as-built
        coordinates), looking *forward*, or with no *on* to the world. Call it for a picture, uint8 [height,
        width, 3]; `.distances()` (m along forward), `.things()` (into `.names`), `.pixel(point)`. *fov_deg*
        is across. All of it can be changed as it runs, so that it zooms, and `.hide` names what it does not
        see. A reading is `w.sensor("eye", cam, rate_hz=30, delay_s=0.05)`; blur, noise and a lens are a function round
        it. *film*: what it saw is shown on the page. In `build`."""
        if self.model is not None:
            raise RuntimeError("a camera is made in `build`; what it looks at can be changed at any time")
        if name in self._cameras:
            raise ValueError(f"there is already a camera called {name!r}")
        made = _beside("dyn_camera").Camera(self, name, on, at_mm, forward, up, fov_deg, width, height, film)
        self._cameras[name] = made
        return made

    def _eyes(self):
        if self._seeing is None:
            self._seeing = _beside("dyn_camera").Eyes(self)
        return self._seeing

    def _geoms_of(self, name):
        got = [g for g in range(self.model.ngeom) if name in (self.owners[g], self._names[g]) or self.of[g] == name != ""]
        if not got:
            raise ValueError(f"a camera hides {name!r}, and nothing is called that")
        return got

    def _filmed(self, cam, rgb):
        if not cam.film:
            return
        film = self._films.setdefault(cam.name, {"t_s": [], "pictures": [], "every": 1, "seen": 0, "next": -1.0})
        if self.t + 1e-9 < film["next"]:
            return
        film["next"] = self.t + 1.0 / self.limits["film_hz"]
        film["seen"] += 1
        if (film["seen"] - 1) % film["every"]:
            return
        film["t_s"].append(round(self.t, 4))
        film["pictures"].append(ds.data_uri(rgb, int(self.limits["film_px"])))
        if len(film["t_s"]) > self.limits["film"] or self.live and len(film["t_s"]) > 2:
            if self.live:
                film["t_s"], film["pictures"] = film["t_s"][-1:], film["pictures"][-1:]
            else:
                film["t_s"], film["pictures"], film["every"] = film["t_s"][::2], film["pictures"][::2], 2 * film["every"]

    # ── what the file is given: the other simulations ───────────────────────

    def value(self, name, default=None):
        """What other simulations say now of *name*, a formula of `world: {values: {name: "=heat.Motor"}}`
        in `simulate("coupled")`; *default* when this run is not coupled. And what is logged here is theirs:
        `world.<name>` in any formula is the last that `log` was given."""
        if name in self._values:
            return self._values[name]
        if default is None:
            raise ValueError(f"nothing gives the value {name!r}: say `values: {{{name!r}: \"=...\"}}` in the world and "
                             f"run it with `coupled`, or give `value` a default")
        return default

    def ask(self, query, **args):
        """Any of the other simulations and measurements, now, of the design the call is about: its answer as
        `simulate` and `measure` give it (`w.ask("propeller", ...)`, `w.ask("mass")`). The run waits
        meanwhile, so what is needed often is asked once, in `build`, over a grid, and read between."""
        if self._talk is None:
            raise RuntimeError("there is no kernel here to ask")
        began = time.monotonic()
        got = self._talk({"ask": str(query), "args": _plain(args)})
        if self._entered:                       # (that time was not the file's)
            self._entered = (self._entered[0], self._entered[1] + time.monotonic() - began, self._entered[2])
        self.asked = getattr(self, "asked", 0.0) + time.monotonic() - began
        if "error" in got:
            raise ValueError(f"{query}: {got['error']}")
        return got["got"]

    # ── what the file is given: where things are ────────────────────────────

    def _id(self, part):
        if part not in self._ids:
            import mujoco
            self._ids[part] = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, part)
            if self._ids[part] < 0:
                raise ValueError(f"there is no part or body {part!r}; the design's are {self.parts}")
        return self._ids[part]

    def at(self, part, point_mm=(0, 0, 0)):
        """Where a point of a part (as-built coordinates, mm) is now: world, m. A body the world
        added is read in its own frame."""
        b = self._id(part)
        return self.data.xpos[b] + self.data.xmat[b].reshape(3, 3) @ (
            self._np.asarray(point_mm, dtype=float) * 1e-3)

    def way(self, part, direction):
        """A direction fixed to a part, as it points now in the world."""
        return self.data.xmat[self._id(part)].reshape(3, 3) @ self._np.asarray(direction, dtype=float)

    def velocity(self, part, point_mm=(0, 0, 0)):
        """(velocity m/s of that point, angular velocity rad/s), both in world axes."""
        import mujoco
        b, out = self._id(part), self._np.zeros(6)
        mujoco.mj_objectVelocity(self.model, self.data, mujoco.mjtObj.mjOBJ_XBODY, b, out, 0)
        arm = self.at(part, point_mm) - self.data.xpos[b]
        return out[3:] + self._np.cross(out[:3], arm), out[:3].copy()

    def push(self, part, force, point_mm=None, torque=None, at=None):
        """Push a part or a body with *force* (N, world) at a point of it (*point_mm*, its own; *at*,
        m, world; else its centre of mass), and turn it with *torque* (N*m, world), for this physics
        step. Many forces at once are arrays [n, 3] with *at* [n, 3]. In `step`."""
        b, np = self._id(part), self._np
        force = np.asarray(force, dtype=float)
        self.data.xfrc_applied[b, :3] += force.reshape(-1, 3).sum(axis=0)
        if at is not None:
            self.data.xfrc_applied[b, 3:] += np.cross(np.asarray(at, dtype=float) - self.data.xipos[b],
                                                      force).reshape(-1, 3).sum(axis=0)
        if point_mm is not None:
            self.data.xfrc_applied[b, 3:] += np.cross(self.at(part, point_mm) - self.data.xipos[b], force)
        if torque is not None:
            self.data.xfrc_applied[b, 3:] += np.asarray(torque, dtype=float)

    # ── what the file is given: seeing ──────────────────────────────────────

    def ray(self, origin, direction, reach=100.0, design=False, but=None):
        """What a ray from *origin* (world, m) meets first within *reach* m: a `Hit`, or None.
        The design itself is not seen unless *design* is True; the name of another design there looks past
        that one and sees this; *but* names one part or body to look past.
        Colours are the things' own, pictures on them included: no light, no shadow."""
        got = self.rays(origin, [direction], reach, design, but)
        if got["geom"][0] < 0:
            return None
        h = Hit()
        h.distance, h.normal = float(got["distance"][0]), got["normal"][0]
        h.point = got["point"][0]
        h.name, h.colour = self._names[int(got["geom"][0])], got["colour"][0]
        h.brightness = float(h.colour.mean())
        return h

    def rays(self, origins, directions, reach=100.0, design=False, but=None):
        """Many rays at once, from one point or each from its own: arrays `geom` (-1: nothing met),
        `distance` (inf), `point`, `normal`, `colour` (the sky's where nothing was met, black with
        none)."""
        import mujoco
        np, m, d = self._np, self.model, self.data
        o, v = np.asarray(origins, dtype=float).reshape(-1, 3), np.asarray(directions, dtype=float).reshape(-1, 3)
        n = max(len(o), len(v))
        o, v = np.broadcast_to(o, (n, 3)), np.broadcast_to(v, (n, 3))
        v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        geom, dist, normal = np.full(n, -1, dtype=np.int32), np.full(n, -1.0), np.zeros((n, 3))
        groups, past = None if design else self._ray_groups, -1 if but is None else self._id(but)
        aside = ([g for g, of in enumerate(self.of) if of == design] if isinstance(design, str) and design else [])
        was = m.geom_rgba[aside, 3].copy()
        m.geom_rgba[aside, 3] = 0.0             # (MuJoCo's rays pass through what is not there to see)
        if n and (o == o[0]).all():
            flat = np.zeros(3 * n)
            mujoco.mj_multiRay(m, d, o[0].copy(), v.reshape(-1), groups, 1, past, geom, dist, flat, n, float(reach))
            normal = flat.reshape(-1, 3)
        else:
            hit = np.zeros(1, dtype=np.int32)
            for i in range(n):
                dist[i] = mujoco.mj_ray(m, d, o[i], v[i], groups, 1, past, hit, normal[i])
                geom[i] = hit[0]
        # a ray that meets a height field just where its cells join can slip between them, down to its
        # floor: such a one is cast again a hair aside
        for g in np.unique(geom[dist >= 0]):
            if self._look.shape[g] == "heights":
                at = np.flatnonzero((geom == g) & (dist >= 0))
                z = (o[at] + v[at] * dist[at, None] - d.geom_xpos[g]) @ d.geom_xmat[g].reshape(3, 3)[:, 2]
                again, hit = np.zeros(3), np.zeros(1, dtype=np.int32)
                for i in at[z < 1e-6]:
                    far = mujoco.mj_ray(m, d, o[i] + [3.1e-6, 1.7e-6, 0], v[i], groups, 1, past, hit, again)
                    if 0 <= far < dist[i] - 1e-5:
                        dist[i], geom[i], normal[i] = far, hit[0], again
        m.geom_rgba[aside, 3] = was
        geom = np.where((dist < 0) | (dist > reach), -1, geom)
        point = o + v * np.where(geom < 0, 0.0, dist)[:, None]
        colour = np.zeros((n, 3))
        self._colours_now()
        for g in np.unique(geom):
            on = geom == g
            if g >= 0:
                rot = d.geom_xmat[g].reshape(3, 3)
                colour[on] = self._look.colour(g, (point[on] - d.geom_xpos[g]) @ rot, normal[on] @ rot)
            elif self._sky is not None:
                colour[on] = ds.sample(np, self._sky, *ds.panorama(np, v[on]))
        return {"geom": geom, "distance": np.where(geom < 0, np.inf, dist), "normal": normal,
                "colour": colour, "point": point}

    def _colours_now(self):
        """The things' colours, read again if the file has changed `w.model.geom_rgba`."""
        if self._seen_rgba is None or not self._np.array_equal(self._seen_rgba, self.model.geom_rgba):
            self._seen_rgba = self.model.geom_rgba.copy()
            self._look.tint()
            return True
        return False

    def look(self, origin, forward, up=(0, 0, 1), fov_deg=60.0, width=32, height=24, reach=100.0,
             design=False, but=None):
        """A picture by rays, *fov_deg* across: (colours [height, width, 3] in 0..1, distances
        [height, width] in m along each ray). No light, shadow, blur or lens: `mujoco.Renderer` has the
        first two, where the computer has OpenGL."""
        np = self._np
        f = np.asarray(forward, dtype=float)
        f = f / np.linalg.norm(f)
        right = np.cross(f, np.asarray(up, dtype=float))
        right /= np.linalg.norm(right)
        top = np.cross(right, f)
        half = math.tan(math.radians(fov_deg) / 2)
        x = ((np.arange(width) + 0.5) / width * 2 - 1) * half
        y = (1 - (np.arange(height) + 0.5) / height * 2) * half * height / width
        v = f + x[None, :, None] * right + y[:, None, None] * top
        got = self.rays(origin, v.reshape(-1, 3), reach, design, but)
        return got["colour"].reshape(height, width, 3), got["distance"].reshape(height, width)

    def read(self, name):
        """The reading of a MuJoCo sensor added in `build` (`w.spec.add_sensor`): an array."""
        return self.data.sensor(name).data.copy()

    # ── what the file is given: sensing, driving, judging ───────────────────

    def sensor(self, name, read, rate_hz=None, delay_s=0.0, unit="", about="", every=False, to=""):
        """Give the controller a reading called *name*: whatever *read*() returns (a number, a text, a
        list, an array, a dict), taken *rate_hz* times a second (every control step if not given) and
        delivered *delay_s* later (a number, or a function that gives one for each sample). It reads the
        last one delivered, and until the first has arrived that first one; with *every*, the list of
        all that arrived since the last control step. *read* returns `w.nothing` for a sample that is
        never delivered. Noise, bias, saturation and failure are the function's own (`w.rng`). *about*
        says, for the answer, what it stands for. *to*: another controller than the call's own, by name (a
        design's is called as it is). A large array (a camera's picture) reaches a Python controller as
        a numpy array. In `build`; *read* is called later, when `w.data` is there."""
        name = f"{to}/{name}" if to else name
        if name in self._sensors:
            raise ValueError(f"there is already a sensor called {name!r}")
        if not callable(read):
            raise TypeError("`read` is a function of no arguments that gives the reading")
        period = None if rate_hz is None else max(1, int(round(1.0 / (float(rate_hz) * self.dt))))
        self._sensors[name] = _Sensor(name, read, period, delay_s if callable(delay_s) else float(delay_s), unit,
                                      about, bool(every), self.limits["trace_numbers"])

    def input(self, name, rest=0.0, low=-1.0, high=1.0, keys=None, pad=None, script=None, unit=""):
        """Something a person moves while they drive on the design page (*keys* {"w": 1, "s":
        -1}: what each key sets while it is down; *pad* "axis1", "-axis1" or "button0" of a game
        controller), and *script* in any other run: a number, [[t, value], ...] held between
        points, or a function of t. The call's `world: {inputs: {name: ...}}` beats the script.
        Returns a function that gives the value now."""
        if name in self._inputs:
            raise ValueError(f"there is already an input called {name!r}")
        made = _Input(name, float(rest), float(low), float(high), dict(keys or {}), pad, script, unit)
        self._inputs[name] = made
        return made

    def command(self, name, default=None, of=""):
        """What the controller (*of*: another than the call's own) last commanded under *name* that is no
        actuator of a joint: a number, or whatever it sent. So a world can model a drive of its own."""
        name = f"{of}/{name}" if of else name
        self._read_commands.add(name)
        return self._commands.get(name, default)

    def log(self, name, value):
        """Keep *value* at this instant under *name*: the run's own traces, in the answer's
        samples, its series file and on the design page."""
        if name not in self._logs:
            self._logs[name] = _Trace(self.limits["trace_numbers"])
        self._logs[name].add(self.t, _plain(value))

    def check(self, name, ok, says=""):
        """What the run was for: *ok* True, False, or None when it could not be told. Said more
        than once, one False decides it, and keeps the first time it was."""
        ok = None if ok is None else bool(ok)
        last = self._checks.get(name)
        if last is None or (last["ok"] is not False and (ok is False or ok is None or last["ok"] is True)):
            self._checks[name] = {"name": name, "ok": ok, "says": str(says), "t_s": round(self.t, 6)}

    def note(self, text):
        """Something the reader should know about this world: what it leaves out or estimates. It
        is carried into the answer's assumptions."""
        text = " ".join(str(text).split())
        if text and text not in self._notes:
            self._notes.append(text)

    def stop(self, why=""):
        """End the run here, as its outcome (not an error)."""
        if self.ended is None:
            self.ended = {"why": str(why), "t_s": round(self.t, 6)}

    # ── the engine's side ───────────────────────────────────────────────────

    def compiled(self, spec_xml):
        """The design's MJCF with what `build` adds: the compiled model."""
        import mujoco
        self.load()
        self.spec = mujoco.MjSpec.from_string(spec_xml)
        # the design's bodies state their mass; what a world adds takes it from its shapes
        self.spec.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_AUTO
        had = len(self.spec.tendons)
        self._design_bodies = set(self.parts) | {b.name for b in self.spec.bodies
                                                 if b.name.startswith("loose:")}
        self._hook("build", self.limits["build_s"])
        if self._cameras:
            self._drawable()
        try:
            with contextlib.chdir(self._here):
                model = self.spec.compile()
        except Exception as exc:
            raise WorldStop(f"MuJoCo could not compile what build() made: {exc}",
                            {"error": str(exc), "stage": "build()"}) from None
        for p in self.parts:
            if mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, p) < 0:
                raise WorldStop(f"build() took the design's part {p!r} out of the model",
                                {"error": "a part is gone", "stage": "build()"})
        if abs(model.opt.timestep - self.dt) > 1e-12:
            self.note(f"build() set the time step to {model.opt.timestep:g} s: it was put back to the "
                      f"run's dt_s, {self.dt:g} s")
            model.opt.timestep = self.dt
        if model.nflex:
            self._left.append("flexible bodies")
        if model.ntendon > had:
            self._left.append("tendons")
        self.model = model
        if self._cameras:
            self._skybox = next((t for t in range(model.ntex) if mujoco.mj_id2name(
                model, mujoco.mjtObj.mjOBJ_TEXTURE, t) == "the sky|seen"), None)
        return model

    def _drawable(self):
        """What cameras see of the designs: each body as it is drawn, in its colour, which touches
        nothing and weighs nothing; and room for a sky."""
        import mujoco
        np, dc = self._np, _beside("dyn_camera")
        off = [g.name for g in self.spec.geoms if g.name.endswith("|seen")]
        for body, rec in self._export["bodies"].items():
            owner = rec.get("part") or f"loose:{body}"
            on, name = self.spec.body(owner), f"{owner}|{body}|seen"
            if on is None or name in off:
                continue
            with open(os.path.join(self._export["folder"], rec["mesh"]), encoding="utf-8") as fh:
                got = json.load(fh)
            v, f = np.array(got["v"], dtype=float).reshape(-1, 3) * 1e-3, np.array(got["f"], dtype=int).reshape(-1, 3)
            self._mesh(name, v, f, dc.creased(np, v, f))
            on.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_MESH, meshname=name, contype=0, conaffinity=0, mass=0,
                        group=1 if not self._design_of.get(owner) else 2,
                        rgba=[*(rec.get("colour") or [0.7, 0.72, 0.75]), 0.0])
        every = [*self.spec.lights]
        if not every:                           # nothing said of light: a sun, and a sky's worth of light all round
            self.spec.worldbody.add_light(name="the sun|seen", type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
                                          pos=[0, 0, 50], dir=[-0.35, 0.25, -0.9], diffuse=[0.55, 0.54, 0.5],
                                          specular=[0.1, 0.1, 0.1], castshadow=True)
            self.spec.visual.headlight.ambient = [0.38, 0.39, 0.42]
            self.spec.visual.headlight.diffuse = [0.12, 0.12, 0.12]
            self.spec.visual.headlight.specular = [0, 0, 0]
        if not any(int(t.type) == int(mujoco.mjtTexture.mjTEXTURE_SKYBOX) for t in self.spec.textures):
            n = 512
            self.spec.add_texture(name="the sky|seen", type=mujoco.mjtTexture.mjTEXTURE_SKYBOX, width=n, height=6 * n,
                                  nchannel=3).data = bytes(18 * n * n)

    def _mesh(self, name, v, f, normals=None, uv=None):
        np = self._np
        made = self.spec.add_mesh(name=name, inertia=_mj().mjtMeshInertia.mjMESH_INERTIA_SHELL)
        made.uservert, made.userface = v.astype(np.float32).reshape(-1), f.astype(np.int32).reshape(-1)
        if normals is not None:
            made.usernormal = normals.astype(np.float32).reshape(-1)
            made.userfacenormal = np.arange(3 * len(f), dtype=np.int32)
        if uv is not None:
            made.usertexcoord, made.userfacetexcoord = uv.astype(np.float32).reshape(-1), f.astype(np.int32).reshape(-1)
        return made

    def _on_cube(self, sky, n):
        """A picture of everything round as a skybox's six, one under the other (`dyn_scene.cube`)."""
        np = self._np
        s = (np.arange(n) + 0.5) / n * 2 - 1
        t, s = np.meshgrid(s, s, indexing="ij")
        one = np.ones_like(s)
        faces = [(one, -t, -s), (-one, -t, s), (s, one, t), (s, -one, -t), (s, -t, one), (-s, -t, -one)]
        c = np.concatenate([np.stack(x, axis=2).reshape(-1, 3) for x in faces])
        way = np.column_stack([c[:, 0], -c[:, 2], c[:, 1]])
        return (ds.sample(np, sky, *ds.panorama(np, way)) * 255).round().astype(np.uint8).reshape(6 * n, n, 3)

    def ready(self, data):
        """The model is made and stands as built: what rays need of it."""
        np, m = self._np, self.model
        self.data = data
        self._look = ds.Look(np, m)
        self._colours_now()
        import mujoco
        self.owners = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, int(b)) or f"body{b}"
                       for b in m.geom_bodyid]
        # whose each geom is: "" this design's, another's name, None the world's
        self.of = [self._design_of.get(o, "") if o in self._design_bodies else None for o in self.owners]
        self.mine = [o is not None for o in self.of]
        geoms = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or "" for g in range(m.ngeom)]
        seen = [g for g, n in enumerate(geoms) if n.endswith("|seen")]
        drawn = {geoms[g].rsplit("|", 1)[0] for g in seen}
        self._drawn = [g for g, n in enumerate(geoms) if n.rsplit("|", 1)[0] in drawn and g not in set(seen)], seen
        self._names = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g)
                       or (self.owners[g] if m.geom_bodyid[g] and not self.mine[g] else f"{self.owners[g]}#{g}")
                       for g in range(m.ngeom)]
        if self._sky is None and self._look.skybox is not None:
            self.sky = self._look.sky
        self._first_rgba = [[round(float(x), 3) for x in c[:3]] for c in self._look.rgba]
        self._gravity = [self.gravity.tolist(), self.gravity.tolist()]
        self._part_ids = {p: self._id(p) for p in self.parts}
        self._movers = [b for b in range(1, m.nbody) if self._moves(b)]

    def _moves(self, b):
        if self._body_name(b) in self._design_bodies:
            return False
        while b:
            if self.model.body_jntnum[b] or self.model.body_mocapid[b] >= 0:
                return True
            b = int(self.model.body_parentid[b])
        return False

    def put(self, bases):
        """Move the free bases to where `w.place` said."""
        self._bases = bases
        mine = [b for b, mode in bases.items() if mode == "table"]
        self._free = next((b for b in mine if not self._design_of.get(b)), None)
        placed, self._placed = self._placed, {}
        import mujoco
        np, m = self._np, self.model
        roots = [*bases, *(b for b in self._design_bodies if b.startswith("loose:"))]
        for design, (p, q) in placed.items():
            q = np.asarray(q) / np.linalg.norm(q)
            for b in [b for b in roots if self._design_of.get(b, "") == design]:
                turned, both, i = np.zeros(3), np.zeros(4), self._id(b)
                if bases.get(b) == "table":
                    a = m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{b}:free")]
                    at, way = self.data.qpos[a:a + 3], self.data.qpos[a + 3:a + 7]
                else:                           # (one that is fixed in space is fixed there instead)
                    at, way = m.body_pos[i], m.body_quat[i]
                mujoco.mju_rotVecQuat(turned, at.copy(), q)
                mujoco.mju_mulQuat(both, q, way.copy())
                at[:], way[:] = turned + p, both

    def hold(self):
        """What the world added, back where `build` put it and at rest, while the design settles."""
        if self._still is None:
            np, m = self._np, self.model
            wide = {0: (7, 6), 1: (4, 3)}
            q, v = [], []
            for j in range(m.njnt):
                if (self._body_name(int(m.jnt_bodyid[j]))) not in self._design_bodies:
                    nq, nv = wide.get(int(m.jnt_type[j]), (1, 1))
                    q += range(int(m.jnt_qposadr[j]), int(m.jnt_qposadr[j]) + nq)
                    v += range(int(m.jnt_dofadr[j]), int(m.jnt_dofadr[j]) + nv)
            self._still = np.array(q, dtype=int), np.array(v, dtype=int), m.qpos0[q].copy()
        q, v, was = self._still
        self.data.qpos[q], self.data.qvel[v] = was, 0.0

    def _body_name(self, b):
        import mujoco
        return mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_BODY, b) or ""

    def began(self):
        self.t = 0.0
        self._move_inputs()
        self._hook("start")
        given = self._given.get("inputs") or {}
        stray = sorted(set(given) - set(self._inputs))
        if stray:
            self.note(f"`inputs` names {', '.join(stray)}, which this world has no input called "
                      f"(its inputs: {', '.join(self._inputs) or 'none'}): not used")
        self._move_inputs()

    def before(self, k, t):
        """The start of physics step *k* (from 0): the inputs, `step()`, the sensors due. Returns
        the forces the file put on (xfrc, qfrc)."""
        self.t = t
        self._move_inputs()
        d = self.data
        d.xfrc_applied[:] = 0
        d.qfrc_applied[:] = 0
        self._jump = 0.0
        self._hook("step")
        forces = d.xfrc_applied.copy(), d.qfrc_applied.copy()
        for s in self._sensors.values():
            if s.period is not None and k % s.period == 0:
                self._sample(s)
        return forces

    def sensors_of(self, who):
        """{the name its controller knows: the sensor} of one controller."""
        names = {n: n.rpartition("/") for n in self._sensors}
        return {(n if not who else tail): self._sensors[n] for n, (head, _, tail) in names.items() if head == who}

    def _sample(self, s):
        def one():
            got = s.read()
            return got if got is _NOTHING else _plain(got, True), float(s.delay() if callable(s.delay) else s.delay)
        value, late = self._enter(f"the sensor {s.name!r}", one)
        if value is _NOTHING:
            s.missed += 1
            return
        late = max(0.0, late)
        s.late = [late if x is None else pick(x, late) for x, pick in zip(s.late, (min, max))]
        s.taken += 1
        bisect.insort(s.waiting, (self.t + late, s.taken, value), key=lambda w: w[:2])     # by when it arrives
        if s.taken == 1:
            s.first = _kept(value)
            if not s.every:
                s.value = value                # (nothing has arrived yet)

    def readings(self, who=""):
        """What a controller is sent now."""
        out = {}
        for name, s in self.sensors_of(who).items():
            if s.period is None:
                self._sample(s)
            come = []
            while s.waiting and s.waiting[0][0] <= self.t + 1e-9:
                come.append(s.waiting.pop(0)[2])
            if s.every:
                s.value = come
            elif come:
                s.value = come[-1]
            v = s.value
            for x in come if s.every else [v]:
                if _number(x):
                    s.low = x if s.low is None else min(s.low, x)
                    s.high = x if s.high is None else max(s.high, x)
            s.trace.add(self.t, _kept(v))
            out[name] = v
        return out

    def _move_inputs(self):
        for i in self._inputs.values():
            given = (self._given.get("inputs") or {})
            if self._live is not None:
                v, i.source = self._live.values.get(i.name, i.rest), "the person"
            elif i.name in given:
                g, i.source = given[i.name], self._given.get("inputs_from") or "the call"
                v = _held(g, self.t, i.rest) if isinstance(g, list) else g
            elif i.script is not None:
                i.source = "its script"
                v = (self._enter(f"the script of the input {i.name!r}", i.script, self.t) if callable(i.script)
                     else _held(i.script, self.t, i.rest) if isinstance(i.script, (list, tuple)) else i.script)
            else:
                v, i.source = i.rest, "rest"
            i.value = min(i.high, max(i.low, float(v)))
            if not i.trace or i.trace[-1][1] != i.value:
                i.trace.append([round(self.t, 9), i.value])

    def take(self, name, command):
        """A command the controller gave that is no actuator's."""
        if isinstance(command, dict) and len(command) == 1 and "value" in command:
            command = command["value"]
        self._commands[name] = command

    def touched(self, d):
        """What of the design is touching what of the world now, and how hard."""
        import mujoco
        f = self._np.zeros(6)
        for i in range(d.ncon):
            g1, g2 = int(d.contact.geom1[i]), int(d.contact.geom2[i])
            if g1 < 0 or g2 < 0 or d.contact.efc_address[i] < 0:
                continue
            a, b = self.of[g1], self.of[g2]     # (two of this one design's own are `contacts`)
            if a == b and (not a or self.owners[g1] == self.owners[g2]):
                continue
            own, its = (g1, g2) if a == "" or (b != "" and a is not None) else (g2, g1)
            part, thing = self.owners[own], self._names[its]
            mujoco.mj_contactForce(self.model, d, i, f)
            row = self._contacts.get((part, thing))
            if row is None:
                row = self._contacts[part, thing] = {"part": part, "thing": thing, "first_t_s": round(d.time, 5),
                                                     "peak_n": 0.0, "peak_t_s": 0.0, "last_t_s": 0.0}
            row["last_t_s"] = round(d.time, 5)
            if f[0] > row["peak_n"]:
                row["peak_n"], row["peak_t_s"] = float(f[0]), round(d.time, 5)

    def touching(self, part, thing=None):
        """Whether a part touches *thing* (the name of a geom, of a body, or of another design's part), or
        anything that is not of its design, now."""
        d = self.data
        for i in range(d.ncon):
            g1, g2 = int(d.contact.geom1[i]), int(d.contact.geom2[i])
            if g1 < 0 or g2 < 0:
                continue
            for own, its in ((g1, g2), (g2, g1)):
                if self.owners[own] == part and self.of[its] != self.of[own] \
                        and thing in (None, self._names[its], self.owners[its]):
                    return True
        return False

    def poses(self):
        """Each part and each thing that moves, now: [x, y, z (mm), w, x, y, z]."""
        d = self.data

        def pose(b):
            return [round(float(x) * 1e3, 3) for x in d.xpos[b]] + [round(float(x), 6) for x in d.xquat[b]]
        return ({p: pose(b) for p, b in self._part_ids.items()}, {str(b): pose(b) for b in self._movers})

    def keep_frame(self, t):
        parts, things = self.poses()
        self._frames["t_s"].append(round(t, 5))
        for have, now in ((self._frames["parts"], parts), (self._frames["things"], things)):
            for name, p in now.items():
                have.setdefault(name, []).append(p)
        if self._colours_now() or self._tinted:       # a thing that changes colour does so on the page
            n = len(self._frames["t_s"])
            for g, was in enumerate(self._first_rgba):
                name, rgb = self._names[g], [round(float(x), 3) for x in self._look.rgba[g, :3]]
                if self.mine[g] or (name not in self._tinted and rgb == was):
                    continue
                self._tinted.setdefault(name, [was] * (n - 1)).append(rgb)
                self._tinted[name] = self._tinted[name][:n]
            self._frames["colours"] = self._tinted

    def things(self):
        """Every shape the world put there, for the page: what, how big (mm), its colour, where."""
        import mujoco
        np, m, d = self._np, self.model, self.data
        out, room = [], self.limits["shape_numbers"]

        def flat(v, places=3, by=1e3):
            return np.round(np.asarray(v, dtype=float).reshape(-1) * by, places).tolist()
        for g in range(m.ngeom):
            b, rgba, name = int(m.geom_bodyid[g]), self._look.rgba[g], self._names[g]
            owner, mine, shape = self.owners[g], self.mine[g], self._look.shape[g]
            if rgba[3] <= 0 or (mine and "|" in name):        # (a design is drawn as it is, below)
                continue
            row = {"name": name, "shape": shape, "colour": [round(float(x), 3) for x in rgba],
                   "size": flat(m.geom_size[g], 4)}
            if shape is None:
                self._left.append(name)
                continue
            if shape in ("mesh", "heights"):
                i = int(m.geom_dataid[g])
                n = (3 * int(m.mesh_vertnum[i]) + 3 * int(m.mesh_facenum[i]) if shape == "mesh"
                     else int(m.hfield_nrow[i]) * int(m.hfield_ncol[i]))
                if n > room:
                    self._left.append(f"{name} ({n} numbers, over `shape_numbers`)")
                    continue
            if g in self._look.worn:
                t = self._look.worn[g][0]
                if t not in self._sent:
                    self._sent[t] = len(self._sent)
                p = self._look.papered(g, 60.0)
                row["papered"] = {"v": flat(p["v"]), "uv": flat(p["uv"], 5, 1), "picture": self._sent[t],
                                  **({"f": p["f"].reshape(-1).tolist()} if "f" in p else {"n": flat(p["n"], 4, 1)})}
            elif shape == "mesh":
                v, f = self._look.mesh(g)
                row.update(v=flat(v), f=f.reshape(-1).tolist())
            elif shape == "heights":
                p = self._look.heights(g)
                row.update(rows=p.shape[0], cols=p.shape[1], size=flat(m.hfield_size[i], 4), z=flat(p[:, :, 2]))
            if mine or b in self._movers:
                row["on"] = {"part": owner} if mine else {"thing": str(b)}
                row["at"] = flat(m.geom_pos[g], 4) + flat(m.geom_quat[g], 7, 1)
            else:
                q = np.zeros(4)
                mujoco.mju_mat2Quat(q, d.geom_xmat[g])
                row["at"] = flat(d.geom_xpos[g], 4) + flat(q, 7, 1)
            out.append(row)
        for body, rec in self._export["bodies"].items():
            owner = rec.get("part") or f"loose:{body}"
            if not self._design_of.get(owner):
                continue                        # the page has this one
            with open(os.path.join(self._export["folder"], rec["mesh"]), encoding="utf-8") as fh:
                got = json.load(fh)
            if len(got["v"]) + len(got["f"]) > room:
                self._left.append(f"{body} ({len(got['v']) + len(got['f'])} numbers, over `shape_numbers`)")
                continue
            b = self._id(owner)
            row = {"name": body, "shape": "mesh", "colour": [*(rec.get("colour") or [0.7, 0.72, 0.75]), 1.0],
                   "crisp": True, "size": [0, 0, 0], "v": [round(x, 3) for x in got["v"]], "f": got["f"]}
            if rec.get("part"):
                row.update(on={"part": owner}, at=[0, 0, 0, 1, 0, 0, 0])
            else:
                row["at"] = flat(d.xpos[b], 4) + flat(d.xquat[b], 7, 1)
            out.append(row)
        if self._left:
            self.note(f"in the simulation and not drawn on the page: {', '.join(dict.fromkeys(self._left))}")
        return out

    def told(self):
        """What the page needs before the first pose: the shapes, the inputs, the parts."""
        if self._told is not None:
            return self._told
        px, self._sent = int(self.limits["picture_px"]), {}
        things = self.things()
        self._told = {"things": things, "follow": self._free or next(iter(self._bases or {}), None),
                "cameras": [c.name for c in self._cameras.values() if c.film],
                "pictures": [ds.data_uri(self._look.texture(t), px) for t in self._sent],
                **({"sky": ds.data_uri(self._sky, px)} if self._sky is not None else {}),
                "inputs": [{"name": i.name, "rest": i.rest, "low": i.low, "high": i.high, "keys": i.keys,
                            "pad": i.pad, "unit": i.unit} for i in self._inputs.values()],
                "bodies": {b: p["name"] for p in self._export["parts"] for b in p["bodies"]
                           if not self._design_of.get(p["name"])}}
        return self._told

    def finished(self, cut, t, crashed=None):
        """`finish()`, and the world's block of the answer. *cut*: why the run ended before its
        time, if something cut it (not the world's own `stop`); *crashed*: the file raised."""
        error, results = None, None
        if crashed is None:
            self.t = t
            try:
                results = _plain(self._hook("finish"))
            except WorldStop as exc:
                error = exc
            except TypeError as exc:
                self.note(f"finish() returned something that cannot be kept ({exc})")
        self.told()                            # (what it cannot draw is among the notes)
        checks, printed = [], self._printed.getvalue()
        for c in self._checks.values():
            row = dict(c, verdict={True: "PASS", False: "FAIL", None: "NOT MEASURED"}[c["ok"]])
            if cut is not None and c["ok"]:
                row.update(ok=None, verdict="NOT MEASURED",
                           why="the run was cut short, so that it held until then does not show it holds")
            checks.append(row)
        unread = sorted(set(self._args) - set(self._arg_read))
        never = sorted(set(self._commands) - self._read_commands)
        sensors = {}
        for n, s in self._sensors.items():
            sensors[n] = {"rate_hz": None if s.period is None else round(1.0 / (s.period * self.dt), 6),
                          "delay_s": _r(s.late[0]) if s.late[0] == s.late[1] else _r(s.late),
                          "samples": s.taken, **({"never_delivered": s.missed} if s.missed else {}),
                          **({"every": True} if s.every else {}), "unit": s.unit, "stands_for": s.about,
                          "first": _r(s.first) if _number(s.first) or len(json.dumps(s.first)) < 400 else "(long)",
                          "min": _r(s.low), "max": _r(s.high)}
        out = {"args": _plain_or_text(self._arg_read), "seed": self.seed, "hooks": self.hooks,
               "sensors": sensors, "checks": checks, "results": results, "ended": self.ended,
               "inputs": {i.name: {"from": i.source, "changes": len(i.trace)} for i in self._inputs.values()},
               "touched": sorted(({**r, "peak_n": round(r["peak_n"], 4)} for r in self._contacts.values()),
                                 key=lambda r: -r["peak_n"]),
               "logs": sorted(self._logs), "notes": list(self._notes),
               "printed": printed[-PRINTED_CHARS:]}
        if len(printed) > PRINTED_CHARS:
            out["printed_in_all"] = (f"{len(printed)} characters: here the last {PRINTED_CHARS}, all of them in "
                                     f"the series file (`world.printed`)")
        thin = {n: t.every for n, t in [*self._logs.items(), *((n, s.trace) for n, s in self._sensors.items())]
                if t.every > 1}
        if self._cameras:
            out["cameras"] = {c.name: {"on": c.on, "pictures": c.taken, "width": c.width, "height": c.height,
                                       "fov_deg": _r(float(c.fov_deg)), "drawn_by": "rays" if self._seeing and
                                       self._seeing.why else "MuJoCo's renderer (OpenGL)"}
                              for c in self._cameras.values()}
            self.note("a camera is a perfect one, with no blur, grain, distortion or exposure but what the file adds; light is "
                      "MuJoCo's: lamps and their shadows, no light from one thing on another")
        if self.designs:
            out["designs"] = self.designs
        out["notes"] = list(self._notes)
        if thin:
            out["thinned"] = thin
            self.note("kept in the series as one in so many, to hold each to `trace_numbers` ("
                      f"{self.limits['trace_numbers']}): " + ", ".join(f"{n} 1 in {k}" for n, k in thin.items()))
            out["notes"] = list(self._notes)
        changed = {n: v for n, v in self.limits.items() if v != LIMITS[n]}
        if changed:
            out["limits"] = changed
        if self._gravity:
            out["gravity_mps2"] = {"start": _r(self._gravity[0]), "end": _r(self._gravity[1])}
        if unread:
            out["args_never_read"] = unread
        if never:
            out["commands_never_read"] = never
        return out, error

    def series(self):
        def plain(trace):
            return [[round(t, 6), _r(v)] for t, v in trace.rows()]
        return {"logs": {n: plain(t) for n, t in self._logs.items()},
                "sensors": {n: plain(s.trace) for n, s in self._sensors.items() if s.trace.kept},
                "films": {n: {k: f[k] for k in ("t_s", "pictures")} for n, f in self._films.items()},
                "printed": self._printed.getvalue(), "frames": self._frames, **self.told(),
                "traces": {i.name: i.trace for i in self._inputs.values()}}

    def numbers(self):
        """The last number logged under each name, for the other simulations."""
        return {n: float(t.last[1]) for n, t in self._logs.items()
                if t.last and _number(t.last[1]) and math.isfinite(t.last[1])}

    def samples(self, times):
        """The numbers logged and sensed, at the answer's sample times (the last value by then)."""
        out, large = {}, []
        for kind, traces in (("logged", {n: t.rows() for n, t in self._logs.items()}),
                             ("sensed", {n: s.trace.rows() if s.trace.kept else [] for n, s in self._sensors.items()}),
                             ("inputs", {i.name: i.trace for i in self._inputs.values()})):
            for name, rows in traces.items():
                if not rows:
                    continue
                if not all(_small(v) or v is None for _, v in rows):
                    large.append(name)
                    continue
                got, k = [], -1
                for t in times:
                    while k + 1 < len(rows) and rows[k + 1][0] <= t + 1e-9:
                        k += 1
                    got.append(None if k < 0 else _r(rows[k][1], 5))
                out.setdefault(kind, {})[name] = got
        if large:
            out["in_the_series_only"] = large
        return out


def called(world):
    """What a world goes by in words: its file, its program, or the designs in it."""
    return world.get("file") or " ".join(map(str, world.get("command") or ())) or "a bare floor"


def for_page(series):
    """A world's series as the page shows it: the readings small enough to be read beside a run."""
    out = {k: v for k, v in series.items() if k != "printed"}
    for kind in ("logs", "sensors"):
        out[kind] = {n: rows for n, rows in (series.get(kind) or {}).items()
                     if all(_small(v) or v is None for _, v in rows)}
    return out


def _plain_or_text(d):
    out = {}
    for k, v in d.items():
        try:
            out[k] = _plain(v)
        except TypeError:
            out[k] = str(v)
    return out


def _mj():
    import mujoco
    return mujoco


class Live:
    """A person driving: the engine keeps to the wall clock, says each pose as one JSON
    line, and reads the person's inputs the same way (`world_drive.py` is the other end)."""

    @classmethod
    def reached(cls, at):
        """To the page's server, which waits at *at* {port, token} on this computer."""
        import socket
        to = socket.create_connection(("127.0.0.1", int(at["port"])), timeout=10)
        to.settimeout(None)
        to.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        made = cls(to.makefile("w", encoding="utf-8"), to.makefile("r", encoding="utf-8"))
        made.say({"token": at["token"]})
        return made

    def __init__(self, out, source):
        self.out, self.source = out, source
        self.values, self.over = {}, None
        self.began = self.next = None
        self.behind = 0.0
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        for line in self.source:
            try:
                got = json.loads(line)
            except ValueError:
                continue
            if got.get("stop"):
                break
            values = got.get("inputs")
            if isinstance(values, dict):
                self.values = {k: float(v) for k, v in values.items() if _number(v) and math.isfinite(v)}
        self.over = True                       # the person stopped, or the page went away

    def say(self, row):
        try:
            self.out.write(json.dumps(row) + "\n")
            self.out.flush()
        except (BrokenPipeError, ValueError, OSError):
            self.over = True

    def _new(self, world):
        """Whether a camera saw something since the last time it was asked."""
        now = [f["t_s"][-1] for f in world._films.values()]
        new, self.filmed = now != getattr(self, "filmed", []), now
        return new

    def keep_time(self, t, world):
        """Say where everything is, as often as a screen shows it, and wait for the clock. Time
        lost when the computer cannot keep up is not made up for: the run is slower then."""
        now = time.perf_counter()
        if self.began is None:
            self.began, self.next, self.first = now - t, t, now
        if t + 1e-9 >= self.next:
            parts, things = world.poses()
            late = now - self.began - t
            if late > 0.1:
                self.behind += late
                self.began += late
            last = {n: t.last[1] for n, t in world._logs.items() if _small(t.last[1])}
            tints = ({name: rgb[-1] for name, rgb in world._tinted.items()})
            self.say({"t": round(t, 4), "parts": parts, "things": things, "logs": last,
                      "sensors": {n: s.value for n, s in world._sensors.items() if _small(s.value)},
                      **({"colours": tints} if tints else {}),
                      "inputs": {i.name: i.value for i in world._inputs.values()},
                      **({"pictures": {n: f["pictures"][-1] for n, f in world._films.items()}} if self._new(world) else {}),
                      "speed": round(t / max(now - self.first, 1e-6), 3) if t > 1 else None})
            self.next = t + 1.0 / 60
        ahead = self.began + t - time.perf_counter()
        if ahead > 0.002:
            time.sleep(ahead)
