"""Several simulations run together over one clock, each driving the others
(docs/sim/coupled.md): `simulate("coupled")`.

    coupled(duration_s, step_s, joints, motion, heat, runs, states, signals, limits, ...)

The caller picks the parts and joins them with formulas (`coupled_expr.py`):

    heat     the bodies' temperatures, by finite elements over time (`coupled_heat.py`)
    joints   joints that follow a formula, at a stated top speed
    motion   or the dynamics engine itself, in step with the rest (`motion.py`), the
             person's own controller included
    runs     ANY other query of `simulate` or `measure`, its arguments holding formulas:
             asked again as those change, or at the nodes of a stated `grid` and read
             straight between them
    states   a quantity with a rate of change (a battery's charge)
    signals  a named formula

EACH STEP: every formula is read at the instant t; what they set is held for the step; then
the heat, joints, states and engine go on to t + step. That is first order in the step, so the
whole is marched again at half of it (`check`) and the answer says how far it moved. A `flow` is
the steady flow at the pose and fan speeds of the instant. IT READS AND NEVER WRITES."""
from __future__ import annotations

import inspect
import itertools
import json
import math
import os
import time

import numpy as np

from . import coupled_expr as ce
from . import fem, files_read, limits as machine, links, mechanics, structural
from .coupled_heat import STATS, Heat, guard
from .model import KernelError
from .stress_inputs import NotMeasured, estimate_words, not_measured, stated

DEFAULT_SECONDS = 120.0
#: The most steps a call takes unless it says `max_steps`, and the history points a signal keeps
#: unless it says `history`.
MAX_TICKS = 4000
HISTORY = 25
#: `step_tolerance`: the half step's peaks and ends may differ by this share of a signal's own
#: range before the answer says that the step is too coarse.
CLOSE = 0.05
#: `grid_tolerance`: past this, what a grid reads between its nodes is not to be judged on.
ROUGH = 0.2
#: What one kept instant takes, for the memory guard: its own overhead, and each name it holds
#: Measured 2026-12-24 on a states-only run with tracemalloc (the kernel's own Python): about
#: 930 bytes and 110 a name, rounded up here.
BYTES_PER_INSTANT, BYTES_PER_NAME = 1500, 150
RESERVED = {"t", "pi", "joint", "heat", "motion", "output", "code", *ce.FUNCTIONS}
NOT_A_RUN = ("coupled", "motion")
ASSUMPTIONS = (
    "within a step what drives each part is held at its value at the step's start (first order in "
    "the step)",
    "a query in `runs` answers for the instant it is asked about: a `flow` is the STEADY flow there, so "
    "air that a moving part drags along or shakes is not in it, nor the time the air takes to change",
)


class _TimeUp(Exception):
    pass


@files_read.said
def coupled(duration_s=None, step_s=None, joints=None, motion=None, heat=None, runs=None, states=None,
            signals=None, limits=None, watch=None, check=True, source=None,
            time_limit_s=DEFAULT_SECONDS, code=None, max_steps=None, history=None,
            max_formula_chars=None, step_tolerance=None, grid_tolerance=None, world=None):
    """See the module's own words and docs/sim/coupled.md."""
    started = time.monotonic()
    longest = None
    if world is not None:               # `motion: {world}`, said shortly
        motion = {**(motion or {}), "world": world}
    try:
        longest = ce.LENGTH.set(_count(max_formula_chars, "max_formula_chars", ce.MAX_LENGTH))
        how = {"max_steps": _count(max_steps, "max_steps", MAX_TICKS),
               "history": _count(history, "history", HISTORY),
               "step": CLOSE if step_tolerance is None else
               structural.number(step_tolerance, "step_tolerance", positive=True),
               "grid": ROUGH if grid_tolerance is None else
               structural.number(grid_tolerance, "grid_tolerance", positive=True)}
        out = _coupled(started, duration_s, step_s, joints, motion, heat, runs, states, signals, limits,
                       watch, check, source, time_limit_s, code, how)
    except NotMeasured as exc:
        out = not_measured(exc.args[0])
    except (KernelError, ValueError, fem.Unavailable) as exc:
        out = not_measured(str(exc))
    finally:
        if longest is not None:
            ce.LENGTH.reset(longest)
    if not out["measured"]:
        out["assumptions"] = list(ASSUMPTIONS)
    out["seconds"] = round(time.monotonic() - started, 2)
    return out


def world_live(motion):
    """Whether a person is driving (`world_drive.py`)."""
    return isinstance(motion, dict) and isinstance(motion.get("world"), dict) and bool(motion["world"].get("live"))


def _count(value, label, default):
    """A whole number above 1 the caller may raise, or *default*."""
    if value is None:
        return default
    return max(2, int(structural.number(value, label, positive=True)))


def _s(x):
    return None if x is None or not math.isfinite(x) else float(f"{x:.6g}")


def _dict(value, label, said):
    if value in (None, {}, []):
        return {}
    if not isinstance(value, dict):
        raise NotMeasured(f"`{label}` is {said}")
    return value


def _fields(raw, allowed, label):
    if not isinstance(raw, dict):
        raise NotMeasured(f"`{label}` is {{{', '.join(allowed)}}}")
    stray = sorted(set(raw) - set(allowed))
    if stray:
        raise NotMeasured(f"`{label}` has no field {stray[0]!r}; its fields are {', '.join(allowed)}")
    return raw


# ── another query, asked as its inputs change ───────────────────────────────

def leaf(answer, path, label):
    """The number at *path* in a query's answer. A row of a list is found by its number, or by the
    body, joint or name it is about."""
    at = answer
    for n, key in enumerate(path):
        got = None
        if isinstance(at, dict):
            if key in at:
                got = at[key]
            elif at.get("measured") is not False:
                raise NotMeasured(f"{label}: there is no {ce.said(path[:n + 1])!r} in its answer; there "
                                  f"is {', '.join(sorted(map(str, at)))}")
        elif isinstance(at, list):
            if isinstance(key, int) and -len(at) <= key < len(at):
                got = at[key]
            else:
                rows = [r for r in at if isinstance(r, dict)]
                named = {str(r[k]): r for k in ("label", "part", "name", "joint", "body") for r in rows
                         if isinstance(r.get(k), str)}
                if str(key) not in named:
                    raise NotMeasured(f"{label}: no row {key!r} at {ce.said(path[:n]) or 'the top'!r}; "
                                      f"the rows are {sorted(named) or f'0 to {len(at) - 1}'}")
                got = named[str(key)]
        at = got
        if at is None:
            break
    if isinstance(at, (bool, int, float)) and math.isfinite(at):
        return float(at)
    why = answer.get("reasons") or [answer.get("summary") or "no reason was given"]
    raise NotMeasured(f"{label}: {ce.said(path)!r} is not a number ({at!r}): {'; '.join(map(str, why))[:600]}")


class Run:
    def __init__(self, name, spec):
        _fields(spec, ("query", "args", "grid", "at", "report"), f"runs.{name}")
        self.name, self.query = name, str(spec.get("query") or "").strip().lower()
        known = queries()
        if self.query not in known:
            raise NotMeasured(f"runs.{name}.query is one of {', '.join(sorted(known))}"
                              + ("; the dynamics engine is `motion`, beside `runs`"
                                 if self.query == "motion" else ""))
        self.args = _dict(spec.get("args"), f"runs.{name}.args", "the query's own arguments")
        if self.query == "flow":        # `detail` would solve two grids at every instant
            self.args = {"converge": False, **self.args}
        self.bound = {where: ce.Formula(text, f"runs.{name}.{ce.said(where)}")
                      for where, text in ce.find(self.args)}
        labels = {ce.said(w): w for w in self.bound}
        self.grid = {}
        for key, nodes in _dict(spec.get("grid"), f"runs.{name}.grid", "{input: [values it is solved "
                                "at]}").items():
            if key not in labels:
                raise NotMeasured(f"runs.{name}.grid names {key!r}, which holds no formula; those that do "
                                  f"are {sorted(labels) or 'none'}")
            if not isinstance(nodes, list) or len(nodes) < 2:
                raise NotMeasured(f"runs.{name}.grid.{key} is a list of two values or more")
            self.grid[labels[key]] = sorted({structural.number(v, f"runs.{name}.grid.{key}") for v in nodes})
        self.at = spec.get("at")
        if self.at is not None and self.grid:
            raise NotMeasured(f"runs.{name}: `grid` is for a run asked throughout, `at` for one asked at "
                              f"chosen instants: give one")
        self.report = [ce.Formula(f"={name}.{r}", f"runs.{name}.report")
                       for r in ([spec["report"]] if isinstance(spec.get("report"), str)
                                 else spec.get("report") or [])]
        self.answers, self.outside, self.visits, self.read = {}, {}, {}, set()

    def ask(self, values, deadline):
        """The query's answer with each formula's place taken by *values* {where: value}."""
        key = tuple(v if isinstance(v, float) else id(v) for v in values.values())
        if key in self.answers:
            return self.answers[key]
        left = deadline - time.monotonic()
        if left < 1:
            raise _TimeUp
        from . import measure
        args = ce.put(self.args, values)
        if "time_limit_s" in inspect.signature(queries()[self.query]).parameters:
            args["time_limit_s"] = min(float(args.get("time_limit_s") or left), left)
        try:
            got = measure.run(self.query, args)
        except (KernelError, ValueError) as exc:
            raise NotMeasured(f"runs.{self.name}{self.where(values)}: {exc}") from None
        self.answers[key] = got
        return got

    def where(self, values):
        said = [f"{ce.said(w)} = {v:g}" for w, v in values.items() if isinstance(v, float)]
        return f" at {', '.join(said)}" if said else ""

    def corners(self, values):
        """[(weight, the inputs)] whose answers are blended for *values*."""
        axes = []
        for where, x in values.items():
            nodes = self.grid.get(where)
            if nodes is None:
                axes.append([(1.0, x if not isinstance(x, float) else float(f"{x:.5g}"))])
                continue
            if not nodes[0] - 1e-9 <= x <= nodes[-1] + 1e-9:
                label = ce.said(where)
                self.outside[label] = max(self.outside.get(label, x), x, key=lambda v: abs(
                    v - min(max(v, nodes[0]), nodes[-1])))
            x = min(max(x, nodes[0]), nodes[-1])
            i = min(max(int(np.searchsorted(nodes, x, "right")) - 1, 0), len(nodes) - 2)
            f = (x - nodes[i]) / (nodes[i + 1] - nodes[i])
            axes.append([(w, v) for w, v in ((1 - f, nodes[i]), (f, nodes[i + 1])) if w > 1e-9])
        return [(math.prod(w for w, _ in pick), dict(zip(values, (v for _, v in pick))))
                for pick in itertools.product(*axes)]

    def blend(self, values, read, deadline):
        """*read*(answer) at *values*, straight between the grid's nodes."""
        parts = self.corners(values)
        if self.grid:
            self.visits[tuple(values.values())] = (max(w for w, _ in parts), dict(values))
        return sum(w * read(self.ask(at, deadline)) for w, at in parts)

    def between(self, deadline):
        """How far the grid's straight lines are from the query itself, at the visited inputs
        farthest from a node: the largest share by which a number that was read differs."""
        far = [v for w, v in self.visits.values() if w < 0.9]
        if not self.grid or not far or not self.read:
            return None
        values = min(self.visits.values(), key=lambda row: row[0])[1]
        rows = {}
        for path in sorted(self.read, key=str):
            read = (lambda a: np.diag(a["exchange"]["w_per_k"])) if path == ("exchange",) else (
                lambda a, path=path: np.array([leaf(a, path, f"runs.{self.name}")]))
            line, true = self.blend(values, read, deadline), read(self.ask(values, deadline))
            ends = [read(a) for a in self.answers.values()]
            size = np.maximum(np.max(np.abs(ends), 0), 1e-12)
            rows[ce.said(path)] = _s(float((np.abs(line - true) / size).max()))
        return {"inputs": {ce.said(k): _s(v) for k, v in values.items()}, "off_by": rows,
                "worst": max(rows.values())}


def queries():
    from . import integrate, measure
    known = {**integrate.QUERIES, **mechanics.QUERIES, **measure.QUERIES}
    return {k: v for k, v in known.items() if k not in NOT_A_RUN}


# ── the instant, and what every name is worth at it ─────────────────────────

class World:
    """What is asked for, read once. `march(step)` runs it."""

    def __init__(self, joints, motion, heat, runs, states, signals, source, duration, deadline,
                 code=None):
        self.deadline, self.duration = deadline, duration
        self.formulas = []
        self.figures = {}
        scene = mechanics.Scene()
        self.records = scene.joints
        self.signals = {n: self._f(v, f"signals.{n}") for n, v in _dict(
            signals, "signals", "{name: formula}").items()}
        self.runs = {n: Run(n, s) for n, s in _dict(runs, "runs", "{name: {query, args, grid | at}}").items()}
        self.states = {}
        for name, s in _dict(states, "states", "{name: {start, rate, min, max}}").items():
            _fields(s, ("start", "rate", "min", "max", "unit"), f"states.{name}")
            if s.get("start") is None or s.get("rate") is None:
                raise NotMeasured(f"states.{name} needs `start`, and `rate`: its change per second")
            self.states[name] = (structural.number(s["start"], f"states.{name}.start"),
                                 self._f(s["rate"], f"states.{name}.rate"),
                                 -math.inf if s.get("min") is None else structural.number(s["min"], "min"),
                                 math.inf if s.get("max") is None else structural.number(s["max"], "max"))
        self.links, self.keys, self.procs = {}, {}, {}
        for name, s in _dict(code, "code", "{name: {file, function, values, state}}").items():
            _fields(s, ("file", "path", "function", "values", "state", "step_limit_s", "seed"),
                    f"code.{name}")
            path = s.get("path") or s.get("file")
            if not isinstance(path, str) or not os.path.isabs(path) or not os.path.isfile(path):
                raise NotMeasured(f"code.{name}.file: {s.get('file')!r} is not a .py file of the project")
            state = _dict(s.get("state"), f"code.{name}.state", "{name: value}, what it starts with")
            values = {str(k): self._f(v, f"code.{name}.values.{k}") for k, v in _dict(
                s.get("values"), f"code.{name}.values", "{name: formula or number}").items()}
            self.links[name] = (path, str(s.get("function") or "link"), values, state,
                                int(structural.number(s.get("seed") or 0, f"code.{name}.seed")),
                                links.STEP_LIMIT_S if s.get("step_limit_s") is None else
                                structural.number(s["step_limit_s"], f"code.{name}.step_limit_s",
                                                  positive=True))
        taken = {}
        for kind, names in (("signals", self.signals), ("states", self.states), ("runs", self.runs),
                            ("code", self.links)):
            for n in names:
                if n in RESERVED or n in taken:
                    raise NotMeasured(f"{kind}.{n}: the name {n!r} is already "
                                      f"{taken.get(n, 'a word of the formulas')}: give another")
                taken[n] = f"one of `{kind}`"
        self.joints = {}
        for name, s in _dict(joints, "joints", "{joint: formula | {target, speed, start}}").items():
            if name not in self.records:
                raise NotMeasured(f"`joints` names {name!r}, which is not a joint. The joints are "
                                  f"{sorted(self.records) or 'none'}")
            s = s if isinstance(s, dict) else {"target": s}
            _fields(s, ("target", "speed", "speed_source", "start"), f"joints.{name}")
            top = None
            if s.get("speed") is not None:
                fig = stated(s["speed"], s.get("speed_source") or source, f"joints.{name}.speed",
                             "deg/s or mm/s")
                self.figures[f"joints.{name}.speed"], top = fig, fig[0]
            self.joints[name] = (self._f(s.get("target"), f"joints.{name}.target"), top,
                                 None if s.get("start") is None else
                                 structural.number(s["start"], f"joints.{name}.start"))
        self.motion = None
        if motion not in (None, {}):
            if self.joints:
                raise NotMeasured("`joints` moves the joints by formula and `motion` by the dynamics "
                                  "engine: give one (a joint the engine is to hold on a path is a "
                                  "`motion.drive`)")
            from .motion import Together
            self.motion = Together(motion, self)
        self.heat = None if heat in (None, {}) else guard(lambda: Heat(heat, duration, deadline))
        if self.heat:
            self.formulas += self.heat.formulas()
            for run, _, _ in self.heat.air:
                if run not in self.runs or self.runs[run].query != "flow":
                    raise NotMeasured(f"heat.air names the run {run!r}; the `flow`s in `runs` are "
                                      f"{sorted(n for n, r in self.runs.items() if r.query == 'flow')}")
                if self.runs[run].at is not None:
                    raise NotMeasured(f"heat.air: the flow {run!r} is asked only `at` chosen instants")
                self.runs[run].args = {**self.runs[run].args, "exchange": True}
        if not (self.joints or self.motion or self.heat or self.states or self.links):
            raise NotMeasured("nothing here changes with time: give `joints`, `motion`, `heat`, "
                              "`states` or `code` (a single simulation is its own query)")
        for r in self.runs.values():
            if r.at is None:
                self.formulas += r.bound.values()
        self.late = sorted({p for f in self.formulas for p in f.before}, key=str)
        self.frames = []

    def _f(self, value, label):
        if value is None:
            raise NotMeasured(f"`{label}` is needed: a number or a formula")
        f = ce.number_or_formula(value, label)
        self.formulas.append(f)
        return f

    # a name's worth

    def look(self, path):
        memo = self.now["memo"]
        if path not in memo:
            if path in self.busy:
                loop = [*self.busy[self.busy.index(path):], path]
                raise NotMeasured(f"these depend on each other at the same instant: "
                                  f"{' -> '.join(ce.said(p) for p in loop)}. Break the ring with "
                                  f"last(name, first): its value one step ago")
            self.busy.append(path)
            try:
                memo[path] = float(self._look(path))
            finally:
                self.busy.pop()
        return memo[path]

    def formula(self, f):
        return f.value(self.look, lambda p: self.now["last"].get(p), self.memory)

    def _look(self, path):
        head, rest, now = path[0], path[1:], self.now
        if path == ("t",):
            return now["t"]
        if head in self.signals and not rest:
            return self.formula(self.signals[head])
        if head in self.states and not rest:
            return now["states"][head]
        if head in self.runs and rest:
            return self._run(head, rest)
        if head == "joint" and rest and rest[0] in self.records and len(rest) <= 2:
            name = rest[0]
            if len(rest) == 1:
                return self._joint(name)
            if rest[1] == "speed":
                return now["speeds"].get(name, 0.0)
        if head == "heat" and rest and self.heat and rest[0] in now["heat"]:
            which = rest[1] if len(rest) == 2 else "max" if len(rest) == 1 else ""
            if which in STATS:
                return now["heat"][rest[0]][which]
        if head in ("motion", "output", "world") and self.motion:
            got = now["motion"].get(path)
            if got is not None:
                return got
            if head == "world" and not now["t"]:
                return 0.0                      # before its first step a world has said nothing but in `start`
        if head in self.links and len(rest) == 1:
            got = self._link(head)
            if rest[0] in got:
                return got[rest[0]]
        raise NotMeasured(f"no name {ce.said(path)!r}. {self.names()}")

    def _link(self, name):
        """What the code of `code.<name>` returns at this instant: called once an instant."""
        done = self.now.setdefault("links", {})
        if name not in done:
            values = {k: self.formula(f) for k, f in self.links[name][2].items()}
            got = self.procs[name].call(self.now["t"], values)
            if set(got) != self.keys.setdefault(name, set(got)):
                raise NotMeasured(f"code.{name}: at t = {self.now['t']:g} s it returned the names "
                                  f"{sorted(got)}, and before {sorted(self.keys[name])}: the names are "
                                  f"to stay the same")
            done[name] = got
            self.now["memo"].update({(name, k): v for k, v in got.items()})
        return done[name]

    # what a number depends on

    def depends(self, formulas, run_at=()):
        """Every name the numbers of *formulas* rest on, through signals, states, runs, code,
        joints, heat and the dynamics engine; "heat" and "motion" stand for all of each, and
        ("run", name) for a query's answers. A doubt about one of them bears on the formulas."""
        seen, todo = set(), [p for f in formulas for p in (*f.names, *f.before)]
        for name in run_at:
            todo.append((name, ""))

        def reads(*them):
            todo.extend(p for f in them for p in (*f.names, *f.before))

        while todo:
            path = todo.pop()
            if path in seen or path == ("t",):
                continue
            seen.add(path)
            head, rest = path[0], path[1:]
            if head in self.signals and not rest:
                reads(self.signals[head])
            elif head in self.states and not rest:
                reads(self.states[head][1])
            elif head in self.runs:
                run = self.runs[head]
                if ("run", head) not in seen:
                    seen.add(("run", head))
                    reads(*run.bound.values())
                    for one in (run.at if isinstance(run.at, list) else [run.at]):
                        if isinstance(one, dict):
                            reads(*(ce.Formula(v, "at") for v in one.values()))
            elif head in self.links:
                reads(*self.links[head][2].values())
            elif head == "joint" and rest:
                seen.add(("joint", rest[0]))
                if rest[0] in self.joints:
                    reads(self.joints[rest[0]][0])
                elif self.motion:
                    todo.append(("motion",))
                else:                           # a gear link may turn it
                    reads(*(j[0] for j in self.joints.values()))
            elif head == "heat" and self.heat and "heat" not in seen:
                seen.add("heat")
                seen.update(("heat", b) for b in self.heat.names)
                reads(*self.heat.formulas())
                todo.extend((r, "exchange") for r, _, _ in self.heat.air)
            elif head in ("motion", "output", "world") and self.motion and "motion" not in seen:
                seen.add("motion")
                seen.update(("joint", j) for j in self.records)
                reads(*(f for fs in self.motion.formulas.values() for f in fs.values()))
        return seen

    def names(self):
        said = ["t"] + [f"joint[{j!r}] and its .speed" if not j.isidentifier() else f"joint.{j} (.speed)"
                        for j in self.records]
        if self.heat:
            said += [f"{ce.said(('heat', b))} (.{', .'.join(STATS)})" for b in self.heat.names]
        said += [*self.signals, *self.states, *(f"{r}.<a number in its answer>" for r in self.runs),
                 *(f"{n}.{k}" for n in self.links for k in sorted(self.keys.get(n, {"<a name it returns>"})))]
        if self.motion:
            said += [ce.said(p) for p in self.now.get("motion", {})]
        return "The names are: " + ", ".join(said)

    def _joint(self, name):
        now = self.now
        if name in now["joints"]:
            return now["joints"][name]
        if name in self.joints:
            return self.formula(self.joints[name][0])
        if self.joints:                 # one that a gear link turns, or that nothing does
            from . import assembly
            driven = {n: self.look(("joint", n)) for n in self.joints}
            return assembly.linked_values(driven).get(name, 0.0)
        return 0.0

    def _inputs(self, run):
        out = {}
        for where, f in run.bound.items():
            out[where] = self.field() if f.names == [("heat", "field")] else self.formula(f)
        return out

    def field(self):
        """The temperatures at every node now, for `stress`'s `thermal.field`."""
        if not self.heat:
            raise NotMeasured("heat.field is the temperatures of `heat`, which is not here")
        return self.now.setdefault("field", {"nodes": self.heat.nodes, "tets": self.heat.tets,
                                             "temps": self.now["temps"][:len(self.heat.nodes)]})

    def _run(self, name, rest):
        run = self.runs[name]
        if run.at is not None and not self.after:
            raise NotMeasured(f"{name!r} is asked only `at` chosen instants, once the clock has stopped, "
                              f"so nothing that runs with the clock can read {ce.said((name, *rest))!r}")
        run.read.add(rest)
        return run.blend(self._inputs(run), lambda a: leaf(a, rest, f"runs.{name}"), self.deadline)

    def _exchange(self, name):
        run, values = self.runs[name], self._inputs(self.runs[name])
        run.read.add(("exchange",))
        first = None

        def read(key):
            def one(answer):
                got = answer.get("exchange")
                if not got:
                    raise NotMeasured(f"runs.{name}: {'; '.join(answer.get('reasons', ['no answer']))}")
                nonlocal first
                first = first or got
                return np.array(got[key], float)
            return run.blend(values, one, self.deadline)

        matrix, fixed, room = read("w_per_k"), read("fixed_w"), read("room_c")
        return {"bodies": first["bodies"], "w_per_k": matrix.tolist(), "fixed_w": fixed.tolist(),
                "room_c": float(room)}

    # the clock

    def _open(self, t, temps, joints, states, moved):
        last = self.now["memo"] if self.frames else {}
        self.now = {"t": t, "memo": {}, "last": last, "temps": temps,
                    "heat": self.heat.stats(temps) if self.heat else {}, "joints": dict(joints),
                    "states": dict(states), "speeds": dict(moved.get("speeds", {})),
                    "motion": moved.get("names", {})}
        self.busy = []

    def _settle(self):
        """Read everything that is asked for at this instant; what it sets is held for the step."""
        for name in self.joints:
            self.look(("joint", name))
        for path in [*((n,) for n in self.signals), *((n,) for n in self.states), *self.late]:
            self.look(path)
        for name in self.links:                 # every one is stepped at every instant
            self.watched.extend(p for p in ((name, k) for k in self._link(name)) if p not in self.watched)
        got = {"rates": {n: self.formula(s[1]) for n, s in self.states.items()},
               "targets": {n: self.formula(s[0]) for n, s in self.joints.items()}}
        if self.heat:
            got["watts"] = [self.formula(f) for f in self.heat.watts]
            films = [tuple(self.formula(f) for f in pair) for pair in self.heat.films]
            blends = {run: self._exchange(run) for run in dict.fromkeys(r for r, _, _ in self.heat.air)}
            got["films"] = films + self.heat.blow(blends, self.now["temps"])
            if any(h < 0 for h, _ in got["films"]):
                raise NotMeasured("a film coefficient came out below 0")
        for path in self.watched:
            self.look(path)
        return got

    def march(self, step, watched):
        """[frames], one an instant. What stopped it early is in `self.cut`."""
        count = max(1, round(self.duration / step))
        self.dt = step = self.duration / count
        self.frames, self.memory, self.cut, self.after = [], {}, None, False
        self.watched = watched
        self.now = {"memo": {}}
        temps = self.heat.begin.copy() if self.heat else None
        if self.heat:
            self.heat.march.joules = {"in": 0.0, "out": 0.0}
        states = {n: s[0] for n, s in self.states.items()}
        joints = {n: s[2] for n, s in self.joints.items() if s[1] is not None and s[2] is not None}
        moved = {}

        def tick(k, engine=None):
            """The instant k: read, keep, and go on. Returns what the engine is to hold."""
            nonlocal temps, joints, states, moved
            if time.monotonic() > self.deadline:
                raise _TimeUp
            if engine is not None:
                moved = engine
                joints = engine["joints"]
            self._open(k * step, temps, joints, states, moved)
            for n, (f, top, _) in self.joints.items():      # one with a top speed starts on its target
                if top is not None and n not in joints:
                    joints[n] = self.now["joints"][n] = self.formula(f)
            got = self._settle()
            order = self.motion.order(self) if self.motion else None
            self.frames.append(self.now)
            if k == count:
                return order
            if self.heat:
                temps = guard(lambda: self.heat.march.advance(temps, step, got["watts"], got["films"]))
            for n, rate in got["rates"].items():
                _, _, low, high = self.states[n]
                states[n] = min(max(states[n] + rate * step, low), high)
            speeds = {}
            for n, (_, top, _) in self.joints.items():
                if top is not None:
                    go = min(max(got["targets"][n] - joints[n], -top * step), top * step)
                    joints[n] += go
                    speeds[n] = go / step
                elif len(self.frames) > 1:
                    speeds[n] = (self.now["memo"][("joint", n)]
                                 - self.frames[-2]["memo"][("joint", n)]) / step
            if not self.motion:
                moved = {"speeds": speeds}
            return order

        self.ticks = count
        try:
            self.procs = {}
            for name, (path, function, _, state, seed, step_limit) in self.links.items():
                self.procs[name] = links.Process(
                    f"code.{name}", path, function, state, seed, step_limit,
                    lambda: self.deadline - time.monotonic())
            if self.motion:
                self.motion.run(step, count, tick, self.deadline)
            else:
                for k in range(count + 1):
                    tick(k)
        except _TimeUp:
            self.cut = "its time limit passed"
        except NotMeasured as exc:
            if not self.frames:
                raise
            self.cut = "; ".join([exc.args[0]] if isinstance(exc.args[0], str) else exc.args[0])
        except (ce.Wrong, fem.Unavailable, links.LinkError) as exc:
            if not self.frames:
                raise
            self.cut = str(exc)
        finally:
            for proc in self.procs.values():
                proc.close()
        if not self.frames:
            raise NotMeasured(f"no instant was reached: {self.cut}")
        while self.motion and self.motion.ended is not None and len(self.frames) > 1 \
                and self.frames[-1]["t"] > self.motion.ended + step:
            self.frames.pop()
        return self.frames

    def at(self, k):
        """Go back to instant *k*, to ask what runs `at` it."""
        self.now, self.busy, self.after = self.frames[k], [], True


# ── the query ───────────────────────────────────────────────────────────────

def _instants(run, world):
    """The frames a run's `at` names: "end", seconds, or {max_of | min_of: formula}."""
    frames, out = world.frames, []
    times = np.array([f["t"] for f in frames])
    for one in run.at if isinstance(run.at, list) else [run.at]:
        if one == "end":
            out.append((len(frames) - 1, "the end"))
        elif isinstance(one, dict) and len(one) == 1 and set(one) <= {"max_of", "min_of"}:
            (which, text), = one.items()
            f = ce.Formula(text, f"runs.{run.name}.at.{which}")
            values = []
            for k in range(len(frames)):
                world.at(k)
                values.append(world.formula(f))
            k = int(np.argmax(values) if which == "max_of" else np.argmin(values))
            out.append((k, f"{'largest' if which == 'max_of' else 'smallest'} {f.text} ({values[k]:.5g})"))
        else:
            t = structural.number(one, f"runs.{run.name}.at")
            if t > times[-1] + 1e-9:
                continue
            out.append((int(np.abs(times - t).argmin()), "asked for"))
    return out


def _limits(raw, world):
    out = []
    if raw in (None, []):
        return out
    for n, row in enumerate(raw if isinstance(raw, list) else [raw]):
        _fields(row, ("of", "max", "min"), f"limits[{n}]")
        if row.get("of") is None or (row.get("max") is None) == (row.get("min") is None):
            raise NotMeasured(f"limits[{n}] is {{of: formula, max}} or {{of: formula, min}}")
        f = ce.number_or_formula(row["of"] if ce.is_formula(row["of"]) else f"={row['of']}", f"limits[{n}].of")
        which = "max" if row.get("max") is not None else "min"
        out.append((f, which, structural.number(row[which], f"limits[{n}].{which}")))
    return out


def _judge(limit, world, rows, cut):
    """One limit over every instant (or those its run was asked at)."""
    f, which, bound = limit
    late = [n for p in f.names for n in [p[0]] if n in world.runs and world.runs[n].at is not None]
    frames = range(len(world.frames)) if not late else sorted({k for n in late for k, _ in rows[n]})
    sign = 1 if which == "max" else -1
    worst = broke = None
    for k in frames:
        world.at(k)
        v = world.formula(f)
        if worst is None or sign * v > sign * worst[0]:
            worst = (v, world.now["t"])
        if broke is None and sign * v > sign * bound:
            broke = world.now["t"]
    if worst is None:
        return {"of": f.text, which: bound, "ok": None, "why": "none of its instants was reached"}
    ok = False if broke is not None else None if cut else True
    return {"of": f.text, which: bound, "ok": ok, "worst": _s(worst[0]), "at_s": _s(worst[1]),
            **({} if broke is None else {"passed_at_s": _s(broke)}),
            **({"why": "kept as far as it ran, which was not to the end"} if ok is None else {})}


def _series(world, paths):
    t = np.array([f["t"] for f in world.frames])
    return t, {p: np.array([f["memo"][p] for f in world.frames]) for p in paths}


def _compare(a, b, t, half):
    """{name: how far the half step's signal is from the full step's, as a share of the signal's own
    range (or a tenth of its size, when it hardly varies: a hundredth of a volt on five is no
    reason for a smaller step)}: the most of its peak, its trough, its end, and the mean distance
    between the two over the time. The last sees a signal that is right but late, which has the same
    peak; it is the mean so that a switch one step later is not taken for a wrong answer."""
    out = {}
    for path, x in a.items():
        y = b[path]
        size = max(np.ptp(x), np.ptp(y), 0.1 * np.abs(x).max(), 0.1 * np.abs(y).max())
        if size <= 1e-12:
            out[path] = 0.0
            continue
        apart = float(np.abs(x - np.interp(t, half, y)).mean())
        out[path] = float(max(abs(x.max() - y.max()), abs(x.min() - y.min()), abs(x[-1] - y[-1]), apart) / size)
    return out


def _memory(instants, names, nodes):
    """Bytes the kept instants are expected to take: the pass, and the one at half its step."""
    return 3 * instants * (BYTES_PER_INSTANT + BYTES_PER_NAME * names + 8 * nodes)


def _bears(scope, deps):
    """Whether a doubt whose *scope* (None: the whole run) bears on what rests on *deps*."""
    return scope is None or any(s in deps or (s[0] in ("motion", "output", "world") and "motion" in deps)
                                for s in scope)


def _coupled(started, duration_s, step_s, joints, motion, heat, runs, states, signals, limits, watch, check,
             source, limit_s, code, how):
    limit = structural.number(limit_s, "time_limit_s", positive=True)
    # the runs asked once the clock has stopped, and the half step, need some of it
    whole = started + limit * 0.95
    if world_live(motion):              # (a person decides how long; its world says at most how long)
        check, how["max_steps"] = False, 10 ** 9
    if duration_s is None:
        raise NotMeasured("`duration_s` is needed: how long the clock runs, s")
    duration = structural.number(duration_s, "duration_s", positive=True)
    step = duration / 100 if step_s is None else structural.number(step_s, "step_s", positive=True)
    asked_steps = max(1, round(duration / step))
    if asked_steps > how["max_steps"]:
        raise NotMeasured(f"{asked_steps:,} steps is more than the {how['max_steps']:,} this call allows: "
                          f"`max_steps` raises it (formulas and signals alone: about "
                          f"{_memory(asked_steps, 5, 0) / 1e6:.3g} MB and {asked_steps * 3 * 2e-5:.2g} s "
                          f"with the half-step check, measured; heat, motion and `runs` take what they "
                          f"take on top, so give `time_limit_s` too); or a larger `step_s` or a shorter "
                          f"`duration_s`")
    world = World(joints, motion, heat, runs, states, signals, source, duration, whole, code)
    late = [r for r in world.runs.values() if r.at is not None]
    world.deadline = started + limit * (0.7 if late else 0.95)
    judged = _limits(limits, world)
    watched = [ce.Formula(w if ce.is_formula(w) else f"={w}", "watch") for w in (
        [watch] if isinstance(watch, str) else watch or [])]
    asked = [p for f in [*(f for f, _, _ in judged), *watched] for p in f.names
             if not (p[0] in world.runs and world.runs[p[0]].at is not None)]
    moving = [("joint", j) for j in (world.records if world.motion else world.joints)]
    paths = list(dict.fromkeys([
        *moving, *([("heat", b) for b in world.heat.names] if world.heat else []),
        *((n,) for n in world.states), *((n,) for n in world.signals), *asked]))
    nodes = len(world.heat.nodes) if world.heat else 0
    expected = _memory(asked_steps, len(paths) + 5, nodes)
    if expected > 2e8:
        big = machine.too_big(expected)
        if big:
            raise NotMeasured(f"{asked_steps:,} instants would not fit in this computer's memory: {big}: "
                              f"a larger `step_s` or a shorter `duration_s`")
    began = time.monotonic()
    world.march(step, paths)
    first, stopped = (world.frames, world.dt), world.cut
    pace = (time.monotonic() - began) / max(len(world.frames), 1)
    t, series = _series(world, paths)
    warnings, doubts, aside = [], [], []

    def doubt(words, scope=None):
        warnings.append(words)
        doubts.append((words, scope))

    if stopped:
        more = (f". At this pace ({pace:.3g} s a step) all of it and the half-step check would take "
                f"about {pace * world.ticks * 3:.3g} s of `time_limit_s`"
                if "time limit" in stopped else "")
        doubt(f"CUT SHORT at {t[-1]:g} of {duration:g} s: {stopped}. Nothing after it is known{more}")
    balance = None
    if world.heat:
        balance = world.heat.balance(world.frames[-1]["temps"])
        if balance["closes"] is False:
            doubt(f"the heat does not balance: {balance['in_j']:g} J in, {balance['out_j']:g} J "
                  f"out, {balance['stored_j']:g} J stored", {"heat"})
        warnings += world.heat.notes

    # what is asked once the clock has stopped
    world.deadline, rows, asked_at = whole, {}, {}
    for run in late:
        rows[run.name], asked_at[run.name] = [], []
        for k, why in _instants(run, world):
            row = {"t_s": _s(world.frames[k]["t"]), "why": why}
            asked_at[run.name].append(row)
            try:
                world.at(k)
                answer = run.ask(world._inputs(run), world.deadline)
            except _TimeUp:
                row["summary"] = "NOT MEASURED: no time was left (`time_limit_s`)"
                continue
            except NotMeasured as exc:
                row["summary"] = f"NOT MEASURED: {exc.args[0]}"
                continue
            rows[run.name].append((k, why))
            row["summary"] = str(answer.get("summary"))[:1500]
            if answer.get("measured") is not False and run.report:
                row["report"] = {}
                for f in run.report:
                    try:
                        row["report"][f.text.split(".", 1)[1]] = _s(world.formula(f))
                    except NotMeasured as exc:
                        row["report"][f.text.split(".", 1)[1]] = f"NOT MEASURED: {exc.args[0]}"
    verdicts = []
    for one in judged:
        try:
            verdicts.append(_judge(one, world, rows, stopped))
        except NotMeasured as exc:
            verdicts.append({"of": one[0].text, one[1]: one[2], "ok": None, "why": str(exc.args[0])})
        except _TimeUp:
            verdicts.append({"of": one[0].text, one[1]: one[2], "ok": None, "why": "no time was left"})

    # is the step fine enough, and are the grids
    trust = {"ran": False, "why": "`check` was false" if not check else "the run was cut short"}
    coarse, moved = {}, {}
    if check and not stopped:
        spent = time.monotonic() - started
        try:
            world.march(first[1] / 2, paths)
            if world.cut:
                raise _TimeUp
            finer, again = _series(world, paths)
            moved = _compare(series, again, t, finer)
            worst = max(moved, key=moved.get) if moved else None
            trust = {"ran": True, "step_s": [_s(first[1]), _s(first[1] / 2)],
                     "moved": {ce.said(p): _s(v) for p, v in moved.items()},
                     "close": all(v <= how["step"] for v in moved.values())}
            half = f"at half of it{' (and of `motion.dt_s`)' if world.motion else ''}"

            def moved_by(p):
                return f"{half} {ce.said(p)} moved by {100 * moved[p]:.2g} % of its range"

            coarse = {p: f"THE STEP IS TOO COARSE: {moved_by(p)}. Give a smaller `step_s`"
                      for p, v in moved.items() if v > how["step"]}
            if coarse:
                warnings.append(coarse[worst])
            aside += [f"{moved_by(p)}: a doubt at the default step_tolerance {CLOSE:g}, not at the "
                      f"{how['step']:g} this call states"
                      for p, v in moved.items() if CLOSE < v <= how["step"]]
        except _TimeUp:
            trust = {"ran": False, "why": f"no time was left for it after {spent:.0f} s"}
        world.frames, world.dt = first
    if not trust["ran"]:
        warnings.append(f"the step was not checked against half of it ({trust['why']})")
    said, estimates = [], []
    for run in world.runs.values():
        row = {"query": run.query}
        if run.grid:
            row["grid"] = {ce.said(k): v for k, v in run.grid.items()}
            try:
                got = run.between(whole)
            except (_TimeUp, NotMeasured):
                got = {"why": "not checked: no time was left, or it could not be solved there"}
            if got:
                row["between_nodes"] = got
                off = got.get("worst", 0)
                if off > CLOSE:
                    words = (f"runs.{run.name}: between its grid's nodes it is off by "
                             f"{100 * off:.2g} % of its largest: give more nodes")
                    if off > how["grid"]:
                        doubt(words + " (NOT SMALL)", {("run", run.name)})
                    else:
                        warnings.append(words)
                        if off > ROUGH:
                            aside.append(f"{words}: a doubt at the default grid_tolerance {ROUGH:g}, not "
                                         f"at the {how['grid']:g} this call states")
        row["solved"] = len(run.answers)
        for where, v in run.outside.items():
            nodes = next(n for k, n in run.grid.items() if ce.said(k) == where)
            warnings.append(f"runs.{run.name}: {where} reached {v:.5g}, outside its grid "
                            f"{nodes[0]:g} to {nodes[-1]:g}, where the end's answer was used")
        if run.name in asked_at:
            row["at"] = asked_at[run.name]
        for a in run.answers.values():
            estimates += [f"runs.{run.name}: {e}" for e in (a.get("estimates") or a.get("guessed") or ())
                          if isinstance(e, str)]
            if a.get("settled") is False:
                words = (f"runs.{run.name}: a flow had not settled: do not trust it; give it a "
                         f"larger `cell_mm`, or this query a longer `time_limit_s`")
                if words not in warnings:
                    doubt(words, {("run", run.name)})
        first_answer = next(iter(run.answers.values()), {})
        row["assumptions"] = list(first_answer.get("assumptions") or [])[:12]
        notes = [w for w in first_answer.get("warnings") or [] if isinstance(w, str)]
        if notes:
            row["warnings"] = notes[:6]
        said.append((run.name, row))
    figures = dict(world.figures)
    assumptions = list(ASSUMPTIONS)
    if world.heat:
        figures.update({f"heat.{k}" if not k.startswith("heat.") else k: v
                        for k, v in world.heat.figures.items()})
        assumptions += ["the heat is solved on the bodies as they were built, whatever the joints do: what "
                        "touches as built conducts throughout", *world.heat.words]
        estimates += [f"heat: {e}" for e in world.heat.extra]
    names, words = estimate_words(figures)
    if words:
        assumptions.append(words)
    engine = world.motion.answer() if world.motion else None
    if engine:
        warnings += engine.pop("warnings")
        estimates += [f"motion: {g}" for g in engine.get("guessed", [])]
    pick = np.unique(np.linspace(0, len(t) - 1, how["history"]).round().astype(int))
    table = {}
    for p, x in series.items():
        top, low = int(x.argmax()), int(x.argmin())
        table[ce.said(p)] = {"start": _s(x[0]), "end": _s(x[-1]), "max": _s(x[top]), "max_at_s": _s(t[top]),
                             "min": _s(x[low]), "min_at_s": _s(t[low]),
                             "history": [[_s(t[i]), _s(x[i])] for i in pick]}
    for (f, _, _), row in zip(judged, verdicts):
        deps = world.depends([f], [p[0] for p in f.names if p[0] in world.runs])
        row["doubts"] = [words for words, scope in doubts if _bears(scope, deps)]
        mine = [p for p in coarse if _bears({p}, deps)]
        if mine:
            row["doubts"].append(coarse[max(mine, key=moved.get)])
    listed = [w for w, _ in doubts]
    if coarse:
        listed.append(coarse[max(coarse, key=moved.get)])
        listed += [w for row in verdicts for w in row.get("doubts", []) if w not in listed]
    ok = None if not verdicts else False if any(v["ok"] is False for v in verdicts) else (
        None if any(v["ok"] is None for v in verdicts) else True)
    estimates = list(dict.fromkeys([*names, *estimates]))
    out = {"measured": True, "status": "CUT SHORT" if stopped else "MEASURED", "ok": ok,
           "reached_s": _s(t[-1]), "duration_s": duration, "step_s": _s(first[1]), "steps": len(t) - 1,
           "signals": table, "limits": verdicts, "runs": dict(said), "step_check": trust,
           "inputs": {k: {"value": v[0], "source": v[2]} for k, v in figures.items()},
           "estimates": estimates, "warnings": list(dict.fromkeys(warnings)),
           "doubts": list(dict.fromkeys(listed)), "assumptions": assumptions}
    if aside:
        out["set_aside"] = aside
    changed = {name: how[key] for name, key, default in (("step_tolerance", "step", CLOSE),
                                                         ("grid_tolerance", "grid", ROUGH))
               if how[key] != default}
    if changed:
        out["tolerances"] = changed
    if asked_steps > MAX_TICKS:
        out["cost"] = {"steps": len(t) - 1, "default_most": MAX_TICKS, "seconds_a_step": _s(pace),
                       "memory_mb_expected": _s(_memory(asked_steps, len(paths), nodes) / 1e6)}
    if world.heat:
        out["heat_balance"] = balance
        out["mesh"] = {"size_mm": _s(world.heat.h), "size_was": world.heat.size_was,
                       "nodes": len(world.heat.nodes), "elements": len(world.heat.tets)}
    if engine:
        out["motion"] = engine
    words = [f"{t[-1]:g} s together: " + ", ".join(filter(None, [
        "heat" if world.heat else "", "joints" if world.joints else "", "motion" if world.motion else "",
        *(f"{n} ({r['query']}, solved {r['solved']} times)" for n, r in said)]))]
    words += [f"{n} {r['start']:g} to {r['end']:g} ({r['min']:g} to {r['max']:g})" for n, r in table.items()]
    words += [f"{v['of']} {'at most' if 'max' in v else 'at least'} {v.get('max', v.get('min')):g}: "
              + ("NOT MEASURED, " + v["why"] if v["ok"] is None else
                 f"{'kept' if v['ok'] else 'BROKEN'}, worst {v['worst']:g} at {v['at_s']:g} s")
              + (" (IN DOUBT, see `doubts`)" if v.get("doubts") else "")
              for v in verdicts]
    if engine and engine.get("world"):
        from .motion import _world_lines
        words += _world_lines(engine["world"])
    if changed:
        words.append("judged with " + ", ".join(f"{k} {v:g}" for k, v in changed.items())
                     + ", not the default")
    out["summary"] = ("CUT SHORT. " if stopped else "") + "; ".join(words)
    json.dumps(out)
    return out
