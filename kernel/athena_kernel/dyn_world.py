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
import importlib.util
import io
import json
import math
import os
import sys
import threading
import time
import traceback

import dyn_scene as ds

#: How long one call into the file may take before the run is ended there. s.
CALL_LIMIT_S = 20.0
#: How long importing it or `build` may take. s.
BUILD_LIMIT_S = 120.0
#: Poses kept a second for the design page, and the most kept.
FRAMES_HZ = 30.0
FRAMES_MAX = 1800
#: Points kept of each trace, numbers of one reading kept in a trace, prints kept.
TRACE_POINTS = 20000
READING_KEPT = 16
PRINTED_CHARS = 2000
#: A mesh or a height field past this many numbers is not sent to the page.
SHAPE_NUMBERS = 600000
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


def _plain(v):
    """*v* as JSON can carry it (numpy arrays and numbers as lists and numbers)."""
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    raise TypeError(f"a {type(v).__name__} is not a number, a text, or a list or dict of them")


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _r(v, places=6):
    if isinstance(v, float):
        return round(v, places) + 0.0 if math.isfinite(v) else None
    if isinstance(v, list):
        return [_r(x, places) for x in v]
    return v


class _Sensor:
    def __init__(self, name, read, period, delay, unit, about):
        self.name, self.read, self.period, self.delay = name, read, period, delay
        self.unit, self.about = unit, about
        self.waiting, self.value, self.fresh = [], None, False
        self.taken, self.low, self.high, self.first = 0, None, None, None
        self.trace = []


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
        self._logs, self._checks, self._notes, self._placed = {}, {}, [], None
        self._limit = float(given.get("call_limit_s") or CALL_LIMIT_S)
        self._entered = None
        self._printed = io.StringIO()
        self._frames = {"t_s": [], "parts": {}, "things": {}}
        self._still = None
        self._contacts, self._ids, self.ended, self._module = {}, {}, None, None
        self._pictures, self._sky, self._skins, self._jump = {}, None, {}, 0.0
        self._gravity = None                   # [as the run began, as it is now]
        self._ray_groups = np.array([1, 0, 1, 1, 1, 1], dtype=np.uint8)   # (the design is group 1)

    # ── running the file ────────────────────────────────────────────────────

    def load(self):
        path = self._given["path"]
        here = os.path.dirname(path)
        if here not in sys.path:
            sys.path.append(here)              # a world may share code with the one beside it
        import random
        random.seed(self.seed)
        self._np.random.seed(self.seed % 2 ** 32)

        def bring():
            with open(path, encoding="utf-8") as fh:
                code = compile(fh.read(), path, "exec")
            spec = importlib.util.spec_from_loader("world_file", loader=None)
            module = importlib.util.module_from_spec(spec)
            module.__file__ = path
            exec(code, module.__dict__)
            return module
        self._module = self._enter("its import", bring, limit=BUILD_LIMIT_S)
        self.hooks = [h for h in HOOKS if callable(getattr(self._module, h, None))]

    def _hook(self, name, limit=None):
        if name not in self.hooks:
            return None
        return self._enter(f"{name}()", getattr(self._module, name), self, limit=limit)

    def _enter(self, what, fn, *args, limit=None):
        """Call into the file. What it raises ends the run naming its line; a call that never
        returns is ended by the watch (`watch`)."""
        outside = self._entered
        self._entered = (what, time.monotonic() + (limit or self._limit), threading.get_ident())
        out, sys.stdout = sys.stdout, self._printed
        try:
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
        here = os.path.dirname(os.path.abspath(self._given["path"]))
        mine = [f for f in frames if os.path.dirname(os.path.abspath(f.filename)) == here]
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
            if name != os.path.basename(self._given["path"]):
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

    def place(self, at_mm=(0, 0, 0), yaw_deg=0.0, turn=None):
        """Start the design moved by *at_mm* and turned by *yaw_deg* about Z through the as-built
        origin (or by *turn*, a quaternion w, x, y, z). A design standing free on the table only."""
        h = math.radians(yaw_deg) / 2
        self._placed = ([float(x) * 1e-3 for x in at_mm],
                        [float(x) for x in (turn or (math.cos(h), 0.0, 0.0, math.sin(h)))])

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

    def wind(self, velocity, on=None, density=1.2, coefficient=1.2):
        """Moving air (or water: *density*, kg/m3) on things for this physics step. *velocity*: m/s
        in world axes, or a function of places [n, 3] (m) giving one each, for shelter, a jet, an
        updraught. *on*: parts of the design or bodies the world added, or one of them; None for
        everything that moves. In `step`.

        Every outside facet moving into the air feels 1/2 rho C u^2 of the flow across it, so a
        thing is pushed, turned and slowed by its own shape. An estimate: see the note it leaves."""
        import mujoco
        np, d, six = self._np, self.data, self._np.zeros(6)
        if on is None:
            on = [*self.parts, *(self._body_name(b) or b for b in self._movers)]
        for name in ([on] if isinstance(on, (str, int)) else on):
            b = name if isinstance(name, int) else self._id(name)
            if b not in self._skins:
                self._skins[b] = self._skin(b)
            mujoco.mj_objectVelocity(self.model, d, mujoco.mjtObj.mjOBJ_BODY, b, six, 0)
            f, tq = self._skins[b].drag(np, d.xmat[b].reshape(3, 3), d.xpos[b], d.xipos[b], six[3:], six[:3],
                                        velocity, density, coefficient)
            d.xfrc_applied[b, :3] += f
            d.xfrc_applied[b, 3:] += tq
        self.note("the wind is an estimate: a pressure on every facet that moves into it, from a stated "
                  "coefficient, with no wake, no lift by suction and no thing in the lee of another (a part is "
                  "only sheltered by itself); `flow` and `wing` compute those")

    def _skin(self, b):
        """What of body *b* the air can reach: the shapes it collides as, less the faces that look
        into another of them."""
        import mujoco
        np, m, d = self._np, self.model, self.data
        mine = [g for g in range(m.ngeom) if int(m.geom_bodyid[g]) == b]
        counted = [g for g in mine if m.geom_contype[g] or m.geom_conaffinity[g]] or mine
        out = []
        for g in counted:
            shape, v, f = self._shape(g), None, None
            if shape == "mesh":
                v, f = self._mesh(g)
            tri = ds.skin(np, shape, m.geom_size[g], v, f).reshape(-1, 3)
            turn = np.zeros(9)
            mujoco.mju_quat2Mat(turn, m.geom_quat[g])
            out.append((tri @ turn.reshape(3, 3).T + m.geom_pos[g]).reshape(-1, 3, 3))
        skin = ds.Skin(np, np.concatenate(out) if out else np.zeros((0, 3, 3)))
        if len(counted) > 1:
            rot, hit, keep = d.xmat[b].reshape(3, 3), np.zeros(1, dtype=np.int32), []
            for p, n in zip(skin.middle, skin.normal):
                n = rot @ n
                far = mujoco.mj_ray(m, d, rot @ p + d.xpos[b] + 1e-5 * n, n, None, 1, -1, hit)
                keep.append(far < 0 or int(hit[0]) not in counted)
            skin.only(np.array(keep, dtype=bool))
        return skin

    # ── what the file is given: the ground, and how things look ─────────────

    def terrain(self, heights, size_m, high_m=None, at_m=(0, 0), cells=129, name="terrain",
                colour=(0.45, 0.5, 0.38), friction=None, image=None, image_m=None, floor=False):
        """Ground of any shape in place of the flat floor (*floor*: keep that too). *heights*, in
        m: a function of (x, y) read at *cells* places each way, an array with its first row at the
        -Y edge, or a picture of the project (its top is +Y; black 0, white *high_m*). *size_m*
        (along X, along Y) about *at_m*. *image* and *image_m*: as `w.image`. Returns a function
        of (x, y) giving the height there, for `w.place`. In `build`."""
        import mujoco
        np = self._np
        size = [float(s) for s in (size_m if np.ndim(size_m) else (size_m, size_m))]
        z = ds.heights(np, heights, size, high_m, int(cells), self._here)
        if high_m is not None and not isinstance(heights, (str, os.PathLike)):
            self.note("terrain: `high_m` is for a picture of heights, and was not used")
        low, rise = float(z.min()), max(float(z.max() - z.min()), 1e-4)
        table = self.spec.geom("table")
        mu = table.friction.copy() if table is not None else [0.6, 0.005, 0.0001]
        if friction is not None:
            mu[0] = float(friction)
        rows, cols = z.shape
        self.spec.add_hfield(name=name, nrow=rows, ncol=cols, userdata=((z - low) / rise).ravel().tolist(),
                             size=[size[0] / 2, size[1] / 2, rise, max(0.1, 0.05 * max(size))])
        self.spec.worldbody.add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_HFIELD, hfieldname=name,
                                     pos=[float(at_m[0]), float(at_m[1]), low], friction=mu,
                                     rgba=[*colour[:3], 1.0])
        if table is not None and not floor:
            table.contype = table.conaffinity = 0
            table.rgba = [0, 0, 0, 0]
        if image is not None:
            self.image(name, image, image_m)

        def height(x, y):
            c = np.clip(((x - at_m[0]) / size[0] + 0.5) * (cols - 1), 0, cols - 1 - 1e-9)
            r = np.clip(((y - at_m[1]) / size[1] + 0.5) * (rows - 1), 0, rows - 1 - 1e-9)
            i, j = int(r), int(c)
            fr, fc = r - i, c - j
            return float((z[i, j] * (1 - fc) + z[i, j + 1] * fc) * (1 - fr)
                         + (z[i + 1, j] * (1 - fc) + z[i + 1, j + 1] * fc) * fr)
        return height

    def image(self, thing, image, metres=None):
        """Lay a picture on a thing the world made (a geom's name; the floor is "table"): a file of
        the project (kept in `worlds/`, or beside it), or an array [rows, columns, 3]. It covers each
        side once, or repeats every *metres* (a number, or wide and high). Cameras and rays see it,
        and so does the page. In `build`."""
        np = self._np
        if metres is not None:
            metres = [float(x) for x in (metres if np.ndim(metres) else (metres, metres))]
            if min(metres) <= 0:
                raise ValueError("w.image: `metres` is how wide and high one picture is, more than 0")
        self._pictures[str(thing)] = (ds.picture(np, image, self._here), metres)

    def sky(self, image):
        """What is beyond everything, on the page and to cameras: a colour [r, g, b], or a picture
        of all that is round (360 by 180 degrees, its middle towards +X, the horizon half way
        up). In any hook before the run."""
        self._sky = ds.picture(self._np, image, self._here, ds.SKY_LONGEST)

    @property
    def _here(self):
        return os.path.dirname(os.path.abspath(self._given["path"]))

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

    def push(self, part, force, point_mm=None, torque=None):
        """Push a part or a body with *force* (N, world) at a point of it (its centre of mass if
        not given), and turn it with *torque* (N*m, world), for this physics step. In `step`."""
        b, np = self._id(part), self._np
        force = np.asarray(force, dtype=float)
        self.data.xfrc_applied[b, :3] += force
        if point_mm is not None:
            self.data.xfrc_applied[b, 3:] += np.cross(self.at(part, point_mm) - self.data.xipos[b], force)
        if torque is not None:
            self.data.xfrc_applied[b, 3:] += np.asarray(torque, dtype=float)

    # ── what the file is given: seeing ──────────────────────────────────────

    def ray(self, origin, direction, reach=100.0, design=False):
        """What a ray from *origin* (world, m) meets first within *reach* m: a `Hit`, or None.
        The design itself is not seen unless *design*. Colours are flat, a picture laid on a thing
        included: no light, no shadow."""
        got = self.rays(origin, [direction], reach, design)
        if got["geom"][0] < 0:
            return None
        h = Hit()
        h.distance, h.normal = float(got["distance"][0]), got["normal"][0]
        h.point = got["point"][0]
        h.name, h.colour = self._names[int(got["geom"][0])], got["colour"][0]
        h.brightness = float(h.colour.mean())
        return h

    def rays(self, origin, directions, reach=100.0, design=False):
        """Many rays from one point at once: arrays `geom` (-1: nothing met), `distance` (inf),
        `point`, `normal`, `colour` (the sky's where nothing was met, black with no `w.sky`)."""
        import mujoco
        np = self._np
        o = np.asarray(origin, dtype=float).reshape(3)
        v = np.asarray(directions, dtype=float).reshape(-1, 3)
        v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        n = len(v)
        geom, dist = np.full(n, -1, dtype=np.int32), np.full(n, -1.0)
        normal = np.zeros(3 * n)
        mujoco.mj_multiRay(self.model, self.data, o, v.reshape(-1),
                           None if design else self._ray_groups, 1, -1, geom, dist, normal, n, float(reach))
        geom = np.where((dist < 0) | (dist > reach), -1, geom)
        away = np.where(geom < 0, np.inf, dist)
        colour = np.where(geom[:, None] < 0, 0.0, self._colours[np.maximum(geom, 0)])
        point, normal = o + v * np.where(geom < 0, 0.0, dist)[:, None], normal.reshape(-1, 3)
        for g, (pixels, metres, shape, half, middle) in self._laid.items():
            on = geom == g
            if on.any():
                rot = self.data.geom_xmat[g].reshape(3, 3)
                p = (point[on] - self.data.geom_xpos[g]) @ rot - middle
                colour[on] = ds.sample(np, pixels, *ds.across(np, shape, half, metres, p, normal[on] @ rot))
        if self._sky is not None and (geom < 0).any():
            colour[geom < 0] = ds.sample(np, self._sky, *ds.panorama(np, v[geom < 0]))
        return {"geom": geom, "distance": away, "normal": normal, "colour": colour, "point": point}

    def look(self, origin, forward, up=(0, 0, 1), fov_deg=60.0, width=32, height=24, reach=100.0,
             design=False):
        """A picture by rays, *fov_deg* across: (colours [height, width, 3] in 0..1, distances
        [height, width] in m along each ray). No light, shadow, blur or lens."""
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
        got = self.rays(origin, v.reshape(-1, 3), reach, design)
        return got["colour"].reshape(height, width, 3), got["distance"].reshape(height, width)

    def read(self, name):
        """The reading of a MuJoCo sensor added in `build` (`w.spec.add_sensor`): an array."""
        return self.data.sensor(name).data.copy()

    # ── what the file is given: sensing, driving, judging ───────────────────

    def sensor(self, name, read, rate_hz=None, delay_s=0.0, unit="", about=""):
        """Give the controller a reading called *name*: whatever *read*() returns (a number, a
        text, a list, an array), taken *rate_hz* times a second (every control step if not
        given) and delivered *delay_s* later. Between samples it reads the last delivered one.
        Until the first has arrived it reads that first one. Noise, bias, saturation and failure
        are the function's own (`w.rng`). *about* says, for the answer, what it stands for. In
        `build`; *read* is called later, when `w.data` is there."""
        if name in self._sensors:
            raise ValueError(f"there is already a sensor called {name!r}")
        if not callable(read):
            raise TypeError("`read` is a function of no arguments that gives the reading")
        period = None if rate_hz is None else max(1, int(round(1.0 / (float(rate_hz) * self.dt))))
        self._sensors[name] = _Sensor(name, read, period, max(0.0, float(delay_s)), unit, about)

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

    def command(self, name, default=None):
        """What the controller last commanded under *name* that is no actuator of a joint: a
        number, or whatever it sent. So a world can model a drive of its own."""
        self._read_commands.add(name)
        return self._commands.get(name, default)

    def log(self, name, value):
        """Keep *value* at this instant under *name*: the run's own traces, in the answer's
        samples, its series file and on the design page."""
        value = _plain(value)
        rows = self._logs.setdefault(name, [])
        if rows and rows[-1][0] == self.t:
            rows[-1][1] = value
        elif len(rows) < 4 * TRACE_POINTS:
            rows.append([self.t, value])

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
        self._design_bodies = set(self.parts) | {b.name for b in self.spec.bodies
                                                 if b.name.startswith("loose:")}
        self._hook("build", BUILD_LIMIT_S)
        try:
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
        self.model = model
        return model

    def ready(self, data):
        """The model is made and stands as built: what rays need of it."""
        np, m = self._np, self.model
        self.data = data
        default = np.array([0.5, 0.5, 0.5, 1.0])
        colours = np.array(m.geom_rgba, dtype=float)
        for g in range(m.ngeom):
            mat = int(m.geom_matid[g])
            if mat >= 0 and np.allclose(colours[g], default):
                colours[g] = m.mat_rgba[mat]
        self._rgba, self._colours = colours, colours[:, :3]
        import mujoco
        self.owners = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, int(b)) or f"body{b}"
                       for b in m.geom_bodyid]
        self.mine = [o in self._design_bodies for o in self.owners]      # a geom of the design
        self._names = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g)
                       or (self.owners[g] if m.geom_bodyid[g] and not self.mine[g] else f"{self.owners[g]}#{g}")
                       for g in range(m.ngeom)]
        self._laid = {}
        for thing, (pixels, metres) in self._pictures.items():
            g = next((i for i, n in enumerate(self._names) if n == thing and not self.mine[i]), None)
            if g is None:
                raise WorldStop(f"w.image names {thing!r}, and the world has no such thing; it has "
                                f"{sorted({n for i, n in enumerate(self._names) if not self.mine[i]})}",
                                {"error": f"no thing {thing!r}", "stage": "build()"})
            shape, half, middle = self._shape(g), np.array(m.geom_size[g]), np.zeros(3)
            if shape == "mesh":
                v = self._mesh(g)[0]
                half, middle = (v.max(0) - v.min(0)) / 2, (v.max(0) + v.min(0)) / 2
            elif shape == "heights":
                half = np.array([*m.hfield_size[int(m.geom_dataid[g])][:2], 0.0])
            elif shape in ("cylinder", "capsule"):
                half = np.array([half[0], half[0], half[1]])
            elif shape == "sphere":
                half = np.full(3, half[0])
            if shape == "plane" and metres is None and min(half[:2]) <= 0:
                raise WorldStop(f"w.image: {thing!r} has no end, so say how big the picture is: "
                                f"w.image({thing!r}, ..., metres=(wide, high))",
                                {"error": "no `metres`", "stage": "build()"})
            self._laid[g] = pixels, metres, shape, half, middle
        self._gravity = [self.gravity.tolist(), self.gravity.tolist()]
        self._part_ids = {p: self._id(p) for p in self.parts}
        self._movers = [b for b in range(1, m.nbody) if self._moves(b)]

    def _shape(self, g):
        import mujoco
        G = mujoco.mjtGeom
        return {int(G.mjGEOM_PLANE): "plane", int(G.mjGEOM_HFIELD): "heights", int(G.mjGEOM_SPHERE): "sphere",
                int(G.mjGEOM_CAPSULE): "capsule", int(G.mjGEOM_ELLIPSOID): "ellipsoid",
                int(G.mjGEOM_CYLINDER): "cylinder", int(G.mjGEOM_BOX): "box",
                int(G.mjGEOM_MESH): "mesh"}.get(int(self.model.geom_type[g]))

    def _mesh(self, g):
        m, i = self.model, int(self.model.geom_dataid[g])
        return (m.mesh_vert[m.mesh_vertadr[i]:m.mesh_vertadr[i] + m.mesh_vertnum[i]].astype(float),
                m.mesh_face[m.mesh_faceadr[i]:m.mesh_faceadr[i] + m.mesh_facenum[i]])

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
        self._free = next((b for b, mode in bases.items() if mode == "table"), None)
        if self._placed is None:
            return
        import mujoco
        np, (p, q) = self._np, self._placed
        q = np.asarray(q) / np.linalg.norm(q)
        free = [b for b, mode in bases.items() if mode == "table"]
        if not free:
            raise WorldStop("the world placed the design, and it is fixed in space: run `motion` with "
                            "`base: \"table\"` for a design that stands free",
                            {"error": "a fixed base cannot be placed", "stage": "build()"})
        for b in free:
            a = self.model.jnt_qposadr[mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, f"{b}:free")]
            turned, both = np.zeros(3), np.zeros(4)
            mujoco.mju_rotVecQuat(turned, self.data.qpos[a:a + 3].copy(), q)
            mujoco.mju_mulQuat(both, q, self.data.qpos[a + 3:a + 7].copy())
            self.data.qpos[a:a + 3] = turned + p
            self.data.qpos[a + 3:a + 7] = both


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

    def _sample(self, s):
        value = self._enter(f"the sensor {s.name!r}", lambda: _plain(s.read()))
        s.taken += 1
        s.waiting.append((self.t + s.delay, value))
        if s.value is None and not s.fresh:
            s.value, s.fresh, s.first = value, True, value      # (nothing has arrived yet)

    def readings(self):
        """What the controller is sent now."""
        out = {}
        for name, s in self._sensors.items():
            if s.period is None:
                self._sample(s)
            while s.waiting and s.waiting[0][0] <= self.t + 1e-9:
                s.value = s.waiting.pop(0)[1]
            v = s.value
            if _number(v):
                s.low = v if s.low is None else min(s.low, v)
                s.high = v if s.high is None else max(s.high, v)
            if _number(v) or (isinstance(v, list) and len(v) <= READING_KEPT and all(map(_number, v))):
                if len(s.trace) < 4 * TRACE_POINTS:
                    s.trace.append([self.t, v])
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
            if self.mine[g1] == self.mine[g2]:
                continue
            own, its = (g1, g2) if self.mine[g1] else (g2, g1)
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
        """Whether a part touches *thing* (a geom's name), or anything of the world, now."""
        d = self.data
        for i in range(d.ncon):
            g1, g2 = int(d.contact.geom1[i]), int(d.contact.geom2[i])
            if g1 < 0 or g2 < 0:
                continue
            own, its = (g1, g2) if self.mine[g1] else (g2, g1)
            if not self.mine[its] and self.owners[own] == part and thing in (None, self._names[its]):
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

    def things(self):
        """Every shape the world put there, for the page: what, how big (mm), its colour, where."""
        import mujoco
        np, m, d = self._np, self.model, self.data
        out, left = [], 0
        for g in range(m.ngeom):
            b, rgba = int(m.geom_bodyid[g]), self._rgba[g]
            owner, mine = self.owners[g], self.mine[g]
            if rgba[3] <= 0 or (mine and int(m.geom_group[g]) == 1):
                continue
            shape = self._shape(g)
            row = {"name": self._names[g], "shape": shape, "colour": [round(float(x), 3) for x in rgba],
                   "size": [round(float(x) * 1e3, 4) for x in m.geom_size[g]]}
            if shape == "mesh":
                v, f = self._mesh(g)
                if v.size + f.size > SHAPE_NUMBERS:
                    left += 1
                    continue
                row.update(v=[round(float(x) * 1e3, 3) for x in v.reshape(-1)], f=f.reshape(-1).tolist())
            elif shape == "heights":
                i = int(m.geom_dataid[g])
                r, c, a = int(m.hfield_nrow[i]), int(m.hfield_ncol[i]), int(m.hfield_adr[i])
                if r * c > SHAPE_NUMBERS:
                    left += 1
                    continue
                size = m.hfield_size[i]
                row.update(rows=r, cols=c, size=[round(float(x) * 1e3, 4) for x in size],
                           z=[round(float(x) * float(size[2]) * 1e3, 3) for x in m.hfield_data[a:a + r * c]])
            elif shape is None:
                left += 1
                continue
            q = np.zeros(4)
            if mine or b in self._movers:
                row["on"] = {"part": owner} if mine else {"thing": str(b)}
                row["at"] = [round(float(x) * 1e3, 4) for x in m.geom_pos[g]] + \
                            [round(float(x), 7) for x in m.geom_quat[g]]
            else:
                mujoco.mju_mat2Quat(q, d.geom_xmat[g])
                row["at"] = [round(float(x) * 1e3, 4) for x in d.geom_xpos[g]] + [round(float(x), 7) for x in q]
            if g in self._laid:
                pixels, metres = self._laid[g][:2]
                row["image"] = ds.data_uri(pixels)
                if metres:
                    row["image_mm"] = [1e3 * x for x in metres]
            out.append(row)
        if left:
            self.note(f"{left} of the world's shapes are in the simulation and not drawn on the page")
        return out

    def told(self):
        """What the page needs before the first pose: the shapes, the inputs, the parts."""
        return {"things": self.things(),
                "follow": self._free,
                **({"sky": ds.data_uri(self._sky)} if self._sky is not None else {}),
                "inputs": [{"name": i.name, "rest": i.rest, "low": i.low, "high": i.high, "keys": i.keys,
                            "pad": i.pad, "unit": i.unit} for i in self._inputs.values()],
                "bodies": {b: p["name"] for p in self._export["parts"] for b in p["bodies"]}}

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
        checks = []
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
                          "delay_s": s.delay, "samples": s.taken, "unit": s.unit, "stands_for": s.about,
                          "first": _r(s.first) if _number(s.first) or len(json.dumps(s.first)) < 400 else "(long)",
                          "min": _r(s.low), "max": _r(s.high)}
        out = {"args": _plain_or_text(self._arg_read), "seed": self.seed, "hooks": self.hooks,
               "sensors": sensors, "checks": checks, "results": results, "ended": self.ended,
               "inputs": {i.name: {"from": i.source, "changes": len(i.trace)} for i in self._inputs.values()},
               "touched": sorted(({**r, "peak_n": round(r["peak_n"], 4)} for r in self._contacts.values()),
                                 key=lambda r: -r["peak_n"]),
               "logs": sorted(self._logs), "notes": list(self._notes),
               "printed": self._printed.getvalue()[-PRINTED_CHARS:]}
        if self._gravity:
            out["gravity_mps2"] = {"start": _r(self._gravity[0]), "end": _r(self._gravity[1])}
        if unread:
            out["args_never_read"] = unread
        if never:
            out["commands_never_read"] = never
        return out, error

    def series(self):
        def thin(rows):
            k = max(1, len(rows) // TRACE_POINTS)
            return [[round(t, 6), _r(v)] for t, v in rows[::k]]
        return {"logs": {n: thin(rows) for n, rows in self._logs.items()},
                "sensors": {n: thin(s.trace) for n, s in self._sensors.items() if s.trace},
                "frames": self._frames, **self.told(),
                "traces": {i.name: i.trace for i in self._inputs.values()}}

    def samples(self, times):
        """The numbers logged and sensed, at the answer's sample times (the last value by then)."""
        out = {}
        for kind, traces in (("logged", self._logs), ("sensed", {n: s.trace for n, s in self._sensors.items()}),
                             ("inputs", {i.name: i.trace for i in self._inputs.values()})):
            for name, rows in traces.items():
                if not rows or not all(_number(v) or (isinstance(v, list) and len(v) <= 8) for _, v in rows[:1]):
                    continue
                got, k = [], -1
                for t in times:
                    while k + 1 < len(rows) and rows[k + 1][0] <= t + 1e-9:
                        k += 1
                    got.append(None if k < 0 else _r(rows[k][1], 5))
                out.setdefault(kind, {})[name] = got
        return out


def _plain_or_text(d):
    out = {}
    for k, v in d.items():
        try:
            out[k] = _plain(v)
        except TypeError:
            out[k] = str(v)
    return out


class Live:
    """A person driving: the engine keeps to the wall clock, says each pose on stdout as one JSON
    line, and reads the person's inputs from stdin (`world_drive.py` is the other end)."""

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
            last = {n: rows[-1][1] for n, rows in world._logs.items() if rows}
            self.say({"t": round(t, 4), "parts": parts, "things": things, "logs": last,
                      "sensors": {n: s.value for n, s in world._sensors.items()
                                  if _number(s.value) or (isinstance(s.value, list)
                                                          and len(s.value) <= READING_KEPT)},
                      "inputs": {i.name: i.value for i in world._inputs.values()},
                      "speed": round(t / max(now - self.first, 1e-6), 3) if t > 1 else None})
            self.next = t + 1.0 / 60
        ahead = self.began + t - time.perf_counter()
        if ahead > 0.002:
            time.sleep(ahead)
