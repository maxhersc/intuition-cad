"""Runs of the fitted airflow engine: started as a process of their own, looked at, stopped,
picked up later.

A run is a folder in `cfd_fetch.home()/runs` named by its exact inputs. `fitted.py` writes the
files of one or two meshes and `plan.json` into it and calls `start`; that starts THIS FILE as a
separate Python, which meshes, solves, watches the forces, stops when they stand still or the
time is up, reads the answers into `result.json`, and removes what is large. It outlives the
call, the tool's wait and the CAD kernel, and never its own minutes.

    status.json     what it is doing now: `look`
    stop            asks it to end: `stop`
    result.json     each mesh's figures, once it is done
    a/, b/          the coarser and the finer mesh's own files

No FreeCAD; numpy, which the CAD kernel's Python has."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

if not __package__:                     # started as a file (`start`): its neighbours are its package
    _here = Path(__file__).resolve().parent
    _package = types.ModuleType("athena_kernel")
    _package.__path__ = [str(_here)]
    sys.modules.setdefault("athena_kernel", _package)
    __package__ = "athena_kernel"

import numpy as np  # noqa: E402

from . import cfd_case, cfd_fetch, cfd_flat, cfd_mesh  # noqa: E402

#: Of the time given, the coarser mesh may take this much.
COARSE_SHARE = 0.35
#: Finished runs keep their flow, for a neighbour to start from, up to this in all.
KEEP_BYTES = float(os.environ.get("AI_CAD_AIRFLOW_KEEP_GB", "2") or 2) * 1e9
#: A run ends itself when less than this is free on the disk.
FREE_BYTES = float(os.environ.get("AI_CAD_AIRFLOW_FREE_GB", "2") or 2) * 1e9
ENDED = ("done", "out of time", "failed", "stopped")


class Failed(RuntimeError):
    """The run has no answer; the message says why."""


class Stopped(Exception):
    pass


def runs() -> Path:
    return cfd_fetch.home() / "runs"


def folder(job) -> Path:
    if not re.fullmatch(r"[0-9a-f]{8,40}", str(job)):
        raise ValueError(f"{job!r} is not the name of a run")
    return runs() / str(job)


def _write(path, data):
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data))
    os.replace(part, path)


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# ── from the caller's side ──────────────────────────────────────────────────

def python():
    """A Python with numpy: the CAD kernel's own, beside its program."""
    beside = Path(os.path.realpath(sys.executable)).parent
    for name in ("python", "python3", "python.exe"):
        if (beside / name).is_file():
            return str(beside / name)
    return sys.executable


def start(job):
    """Start the run whose files are in its folder."""
    where = folder(job)
    _write(where / "status.json", {"state": "starting", "at": time.time()})
    own = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x08000200}
    with open(where / "runner.log", "w") as log:
        proc = subprocess.Popen([python(), "-I", str(Path(__file__).resolve()), str(where)], stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, cwd=str(where), close_fds=True, **own)
    _write(where / "started.json", {"pid": proc.pid, "at": time.time()})
    return proc.pid


def _ours(pid, where):
    """Whether process *pid* is this run's: numbers are used again."""
    if not pid or not cfd_fetch.alive(pid):
        return False
    done = subprocess.run(["ps", "-o", "stat=,command=", "-p", str(pid)], capture_output=True, text=True)
    return str(where) in done.stdout and not done.stdout.strip().startswith("Z")


def look(job):
    """What a run is doing: its status, with `state` "failed" for one whose process is gone. None
    when there is no such run."""
    where = folder(job)
    said = _read(where / "status.json")
    if said is None:
        return None
    if said["state"] not in ENDED:
        pid = (_read(where / "started.json") or {}).get("pid")
        if not _ours(pid, where):
            said = _read(where / "status.json") or said      # it may have ended while we looked
            if said["state"] not in ENDED and time.time() - said.get("at", 0) > 3:
                _end_orphans(said, where)
                tail = (where / "runner.log").read_text(errors="replace")[-400:] if (
                    where / "runner.log").is_file() else ""
                said = {**said, "state": "failed", "why": "the process that ran it is gone" + (
                    f": {tail.strip()}" if tail.strip() else " (the computer slept or restarted, or it was ended)")}
                _write(where / "status.json", said)
                clean(where, everything=True)
    return said


def _end_orphans(said, where):
    child = said.get("child")
    if child and _ours(child, where):
        with contextlib.suppress(OSError):
            os.killpg(child, signal.SIGKILL)


def stop(job, wait=20.0):
    """End a run: its programs are stopped and its files removed. The status it ended with."""
    where = folder(job)
    said = look(job)
    if said is None or said["state"] in ENDED:
        return said
    (where / "stop").touch()
    until = time.monotonic() + wait
    while time.monotonic() < until:
        said = look(job)
        if said["state"] in ENDED:
            break
        time.sleep(0.2)
    return said


def wait(job, seconds):
    until = time.monotonic() + seconds
    while True:
        said = look(job)
        if said is None or said["state"] in ENDED or time.monotonic() >= until:
            return said
        time.sleep(0.25)


def result(job):
    return _read(folder(job) / "result.json")


def clean(where, everything=False):
    """Remove what is large. A finished run keeps its finer mesh's flow unless *everything*."""
    if os.environ.get("AI_CAD_AIRFLOW_KEEP_FILES"):
        return
    for case in (where / "a", where / "b"):
        if not case.is_dir():
            continue
        if everything:
            shutil.rmtree(case, ignore_errors=True)
            continue
        for item in list(case.iterdir()):
            kept = item.name == "postProcessing" or (case.name == "b" and (
                item.name.startswith("processor") or item.name in ("constant", "system") or item.name.isdigit()))
            if not kept:
                shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)


def size_of(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def prune(keep=KEEP_BYTES):
    """Past *keep* bytes the flows of the runs longest unused go; their answers stay."""
    rows = []
    for where in runs().iterdir() if runs().is_dir() else []:
        said = _read(where / "status.json") or {}
        if said.get("state") in ENDED:
            rows.append((where.stat().st_mtime, where, sum(size_of(p) for p in _flow(where))))
    total = sum(r[2] for r in rows)
    for _, where, size in sorted(rows, key=lambda r: r[0]):
        if total <= keep:
            break
        for path in _flow(where):
            shutil.rmtree(path, ignore_errors=True)
        total -= size


def _flow(where):
    """The folders that hold a finished run's mesh and flow."""
    case = where / "b"
    return [p for p in (case.iterdir() if case.is_dir() else []) if p.is_dir() and (
        p.name.startswith("processor") or p.name == "constant" or p.name.isdigit())]


def has_flow(job, cores):
    """Whether a finished run still holds a flow that one on *cores* processes can start from."""
    case = folder(job) / "b"
    return case.is_dir() and len(list(case.glob("processor*"))) == (cores if cores > 1 else 0) and bool(_flow(folder(job)))


# ── the runner ──────────────────────────────────────────────────────────────

class Runner:
    def __init__(self, where):
        self.where = where
        self.plan = _read(where / "plan.json")
        self.began = time.monotonic()
        self.ends = self.began + 60 * float(self.plan["minutes"])
        self.status = {"state": "running", "pid": os.getpid(), "minutes": self.plan["minutes"]}
        self.child = None
        self.peak = 0
        self.env = self.mpi = None

    def say(self, **more):
        self.status.update(more, at=time.time(), elapsed_s=round(time.monotonic() - self.began, 1))
        _write(self.where / "status.json", self.status)

    def kill(self):
        if self.child is None or self.child.poll() is not None:
            return
        for sig, patience in ((signal.SIGTERM, 8), (signal.SIGKILL, 8)):
            with contextlib.suppress(OSError):
                os.killpg(self.child.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.child.wait(patience)
                break

    def guard(self):
        if (self.where / "stop").exists():
            raise Stopped
        free = shutil.disk_usage(self.where).free
        if free < FREE_BYTES:
            raise Failed(f"only {free / 1e9:.1f} GB was left on the disk, so it was ended")

    def do(self, case, words, log, ends, parallel=False, watch=None, plain=False):
        """One of OpenFOAM's programs on *case* (or with *plain* any other), its output in *log*.
        Returns the exit code, or None when the time ran out and it was ended. *watch* is asked
        every second or so."""
        exe = words[0] if plain else shutil.which(words[0], path=self.env["PATH"])
        if exe is None:
            raise Failed(f"{words[0]} is not in this OpenFOAM")
        argv = [exe, *words[1:], *([] if plain else ["-case", str(case)])]
        if parallel and self.plan["cores"] > 1:
            argv = [*self.mpi(self.plan["cores"]), *argv, "-parallel"]
        with open(case / log, "w") as out:
            self.child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=None if plain else self.env,
                                          cwd=str(case), start_new_session=True)
            self.say(child=self.child.pid)
            tick = 0.05
            while self.child.poll() is None:
                time.sleep(tick)
                tick = min(1.0, tick * 1.5)
                try:
                    self.guard()
                    if watch:
                        watch()
                except BaseException:
                    self.kill()
                    raise
                if time.monotonic() > ends:
                    self.kill()
                    return None
        return self.child.returncode

    def need(self, case, words, log, ends, parallel=False):
        code = self.do(case, words, log, ends, parallel)
        if code is None:
            raise Failed(f"the time ran out while {words[0]} was still at the {self.status.get('mesh')} mesh "
                         f"({self.plan['minutes']:g} minutes in all): give more `minutes`, or larger cells")
        if code:
            raise Failed(f"{words[0]} could not finish: {why(case / log)}")
        return (case / log).read_text(errors="replace")

    def run(self):
        out = {"program": self.plan["program"], "meshes": []}
        program = cfd_fetch.Program(**self.plan["program"])
        with cfd_fetch.ready(program) as (self.env, self.mpi):
            if self.plan["cores"] > 1 and self.mpi is None:
                self.plan["cores"] = 1
                out["note"] = "no MPI was found beside it, so one core was used"
            rows = self.plan["meshes"]
            before = self.plan.get("seed")
            for i, row in enumerate(rows):
                last = i == len(rows) - 1
                ends = self.ends if last else self.began + (self.ends - self.began) * COARSE_SHARE
                try:
                    got = self.solve(row, before, ends)
                except Failed as exc:
                    if last or time.monotonic() > self.ends - 5:
                        raise
                    got = {"name": row["name"], "failed": str(exc)}
                out["meshes"].append(got)
                if not got.get("failed"):
                    before = str(self.where / row["folder"])
        out["seconds"] = round(time.monotonic() - self.began, 1)
        _write(self.where / "result.json", out)
        final = out["meshes"][-1]
        self.say(state="done" if final["settled"] else "out of time", child=None)

    def solve(self, row, before, ends):
        case, cores = self.where / row["folder"], self.plan["cores"]
        began = time.monotonic()
        self.say(mesh=row["name"], doing="making the mesh", step=0)
        layers, flat = {}, row.get("flat")
        if flat:
            code = self.do(case, [flat["gmsh"], str(case / "section.geo"), "-2", "-format", "msh22", "-o",
                                  str(case / "section.msh")], "log.gmsh", ends, plain=True)
            if code or not (case / "section.msh").is_file():
                raise Failed(f"gmsh could not mesh the section: {why(case / 'log.gmsh')}")
            try:
                cfd_flat.to_foam(case, flat["axis"], flat["low"], flat["high"], flat["sides"])
            except cfd_flat.BadMesh as exc:
                raise Failed(f"{exc}. Fewer or thinner `layers`, or smaller cells in `detail`, may mend it") from None
        else:
            self.need(case, ["blockMesh"], "log.block", ends)
        if cores > 1:
            self.need(case, ["decomposePar", "-force"], "log.decompose", ends)
        if row["skins"] and not flat:
            text = self.need(case, ["snappyHexMesh", "-overwrite"], "log.snappy", ends, True)
            layers = cfd_mesh.read_layers(text, set(row["skins"]))
        if row["openings"]:
            self.need(case, ["topoSet"], "log.topo", ends, True)
            self.need(case, ["createPatch", "-overwrite"], "log.patches", ends, True)
        self.do(case, ["checkMesh"], "log.check", ends, True)
        check = cfd_mesh.read_check((case / "log.check").read_text(errors="replace"))
        if not check["cells"]:
            raise Failed(f"no mesh came out: {why(case / 'log.check')}")
        self.need(case, ["renumberMesh", "-overwrite"], "log.renumber", ends, True)
        meshed = time.monotonic() - began
        self.say(doing="solving", cells=check["cells"], mesh_seconds=round(meshed, 1))
        places = sorted(case.glob("processor*")) if cores > 1 else [case]
        tried = 0
        for tried, relax in enumerate(cfd_case.RELAX):
            for place in places:
                shutil.rmtree(place / "0", ignore_errors=True)
                shutil.copytree(case / "0.orig", place / "0")
            shutil.rmtree(case / "postProcessing", ignore_errors=True)
            cfd_case.write_relaxation(case, relax)
            started = self.begin(case, before if not tried else None, ends)
            history = Watch(self, case, row, ends)
            code = self.do(case, ["simpleFoam"], "log.solve", ends + 60, True, history)
            if code == 0:
                break
            if code is None:
                raise Failed("it did not end when it was told to")
            if time.monotonic() > ends - 10:
                break
            self.say(doing="solving again, more cautiously: it blew up")
        if code:
            raise Failed(f"the solver blew up, twice: {why(case / 'log.solve')}" if tried else
                         f"the solver blew up: {why(case / 'log.solve')}")
        got = gather(case, row, self.plan)
        # the few steps it takes to end must not undo what two looks found
        got["settled"] = got["settled"] or history.asked == "still"
        got.update(ended=history.asked, name=row["name"], cells=check["cells"], faults=check["faults"], layers=layers,
                   started_from=started, cautious=bool(tried), mesh_seconds=round(meshed, 1),
                   solve_seconds=round(time.monotonic() - began - meshed, 1))
        return got

    def begin(self, case, before, ends):
        """The first guess: the flow of a solved run, else the flow with no friction."""
        if before:
            # never `-consistent`: that takes the other run's stream at the sides as well
            (case / "system" / "mapFieldsDict").write_text(
                cfd_mesh.HEAD % ("dictionary", "mapFieldsDict") + "patchMap ();\ncuttingPatches ();\n")
            code = self.do(case, ["mapFieldsPar" if self.plan["cores"] > 1 else "mapFields", before,
                                  "-sourceTime", "latestTime"], "log.map", ends, True)
            if code == 0:
                return "a neighbour" if before == self.plan.get("seed") else "the coarser mesh"
        self.do(case, ["potentialFoam", "-writephi"], "log.potential", ends, True)
        return "a flow without friction"


class Watch:
    """Looks at the forces while the solver runs, says how far it is, and has it write and stop
    when they stand still or the time is nearly up."""

    def __init__(self, runner, case, row, ends):
        self.runner, self.case, self.row, self.ends = runner, case, row, ends
        self.next, self.asked = 0.0, None      # why it was told to end: "still", "time", "steps"
        self.still = 0                          # the steps at the last look, if it stood still then

    def __call__(self):
        now = time.monotonic()
        if now < self.next or self.asked:
            return
        self.next = now + 3
        got = standing(self.case, self.row, self.runner.plan["within"])
        n = got["steps"] if got else 0
        # twice in a row, some steps apart: one look can catch a slow swing at its turn
        twice = bool(got and got["settled"] and 0 < self.still < n)
        if not (got and got["settled"]):
            self.still = 0
        elif not self.still:
            self.still = n
        self.runner.say(step=n, residuals=residuals(self.case / "log.solve"),
                        still_to_come=None if not got or got["worst"] is None else float(f"{got['worst']:.3g}"),
                        forces_now=got["now"] if got else None)
        # room to write the answer: a step or two and the fields
        late = now > self.ends - max(5.0, 0.03 * (self.ends - self.runner.began))
        self.asked = "still" if twice else "time" if late else \
            "steps" if self.row.get("most_steps") and n >= self.row["most_steps"] else None
        if self.asked:
            path = self.case / "system" / "controlDict"
            path.write_text(path.read_text().replace("stopAt endTime;", "stopAt writeNow;"))


def standing(case, row, within):
    """How still the figures stand: {steps, settled, worst (the share still to come), now}."""
    histories, steps, now = [], 0, {}
    for key in row["bodies"]:
        at, push, rub, _ = cfd_case.forces(case, key)
        if len(at):
            histories.append(push + rub)
            steps, now[key] = int(at[-1]), [float(f"{v:.4g}") for v in (push + rub)[-1]]
    size = [float(np.linalg.norm(h[-1])) for h in histories]
    scales = [max(s, 0.05 * max(size)) for s in size]
    for name in row["watched"]:
        at, q = cfd_case.through(case, name)
        if len(at):
            histories.append(q[:, None])
            scales.append(max(float(np.abs(q[-1])), 1e-30))
            steps = int(at[-1])
    if not histories:
        return None
    got = [cfd_case.settled(h, s, within) for h, s in zip(histories, scales)]
    if any(g is None for g in got):
        return {"steps": steps, "settled": False, "worst": None, "now": now}
    return {"steps": steps, "settled": all(g["settled"] for g in got), "now": now,
            "worst": max(float(np.linalg.norm(g["to_come"])) / max(s, 1e-300) for g, s in zip(got, scales))}


def residuals(log):
    """The last step's first residual of each quantity."""
    with contextlib.suppress(OSError), open(log, "rb") as fh:
        fh.seek(max(0, os.path.getsize(log) - 6000))
        found = re.findall(r"Solving for (\w+), Initial residual = ([-\d.e+]+)", fh.read().decode(errors="replace"))
        return {q: float(v) for q, v in found}
    return {}


def why(log):
    """What a program said when it failed, in a line or two."""
    text = Path(log).read_text(errors="replace") if Path(log).is_file() else ""
    got = re.search(r"FOAM FATAL(?: IO)? ERROR[^\n]*\n(.*?)(?:\n\s*\n|From |FOAM exiting|$)", text, re.S)
    if got and got.group(1).strip():
        return " ".join(got.group(1).split())[:400]
    if re.search(r"sigFpe|Floating point exception|SIGFPE", text, re.I):
        return "its numbers grew without limit (a floating point exception)"
    return " ".join(text.split()[-40:])[-400:] or "it said nothing"


# ── the figures of one solved mesh ──────────────────────────────────────────

def gather(case, row, plan):
    """What one mesh's run gives, plain numbers in SI units."""
    rho = plan["density"]
    stand = standing(case, row, plan["within"])
    out = {"steps": stand["steps"] if stand else 0, "settled": bool(stand and stand["settled"]),
           "residuals": residuals(case / "log.solve"), "bodies": {}, "through": {}, "pressure": {},
           "fastest_m_s": cfd_case.fastest(case)}
    for key in row["bodies"]:
        steps, push, rub, moment = cfd_case.forces(case, key)
        whole = push + rub
        if not len(steps) or not whole.any():
            out["bodies"][key] = {"lost": True}     # no skin in the mesh: between the cells, or out of the fluid
            continue
        got = cfd_case.settled(whole, max(np.linalg.norm(whole[-1]), 1e-300), plan["within"])
        n = max(cfd_case.LEAST, int(cfd_case.WINDOW * len(whole)))
        mine = {"pressure_n": push[-n:].mean(0).tolist(), "friction_n": rub[-n:].mean(0).tolist(),
                "moment_nm": moment[-n:].mean(0).tolist(),
                "swing_n": ((whole[-n:].max(0) - whole[-n:].min(0)) / 2).tolist(),
                "to_come_n": (got["to_come"] if got else np.abs(whole[-1] - whole[len(whole) // 2])).tolist()}
        skin = cfd_case.surface(case, f"skin_{key}", rho)
        if skin is not None and len(skin["areas"]):
            mine.update(on_skin(skin, plan.get("stream"), key in plan.get("turning", [])))
            np.savez_compressed(case.parent / f"skin_{case.name}_{key}.npz", **{
                k: v.astype(np.float32) for k, v in skin.items()})
        if not np.isfinite(whole[-1]).all():
            raise Failed("the forces are not numbers")
        out["bodies"][key] = mine
    for name in row["flows"]:
        steps, q = cfd_case.through(case, name)
        if len(q):
            n = max(cfd_case.LEAST, int(cfd_case.WINDOW * len(q)))
            out["through"][name] = float(q[-n:].mean())
        _, p = cfd_case.pressure_on(case, name, rho)
        if len(p):
            out["pressure"][name] = float(p[-n:].mean())
    for name, want in (plan.get("stated_m3_s") or {}).items():
        got = -out["through"].get(name, 0.0)
        if abs(got - want) > 0.01 * abs(want):
            raise Failed(f"{got:.4g} m3/s came in where {want:.4g} was stated, so what was solved is not what was asked")
    if plan.get("probes"):
        out["probes"] = cfd_case.points(case, len(plan["probes"]), rho)
    planes = []
    for i, (axis, _) in enumerate(plan.get("planes") or []):
        cut = cfd_case.surface(case, f"plane_{i}", rho)
        if cut is None or not len(cut["areas"]):
            planes.append(None)
            continue
        q = cut["U"][:, axis] * np.linalg.norm(cut["areas"], axis=1)
        planes.append([float(q[q > 0].sum()), float(-q[q < 0].sum())])
    if planes:
        out["planes"] = planes
    return out


#: A skin that faces down the stream more squarely than this always lets the flow go; one the
#: stream runs along by more than `ALONG` has let it go where its friction points backward.
SQUARE, ALONG = 0.9, 0.3


def on_skin(skin, stream, turning):
    """Wall distance, pressure's ends, and how much of the skin the flow has left."""
    size = np.linalg.norm(skin["areas"], axis=1)
    total = float(size.sum())
    out = {"wetted_m2": total}
    if "p" in skin:
        for name, at in (("p_min", int(skin["p"].argmin())), ("p_max", int(skin["p"].argmax()))):
            out[name] = [float(skin["p"][at]), skin["centres"][at].tolist()]
    if "y_plus" in skin:
        order = np.argsort(skin["y_plus"])
        share = np.cumsum(size[order]) / total
        out["y_plus"] = [float(skin["y_plus"][order[min(np.searchsorted(share, s), len(order) - 1)]])
                         for s in (0.05, 0.5, 0.95)]
        between = (skin["y_plus"] > 5) & (skin["y_plus"] < 30)
        out["y_plus_between"] = float(size[between].sum() / total)
    if stream is not None and np.linalg.norm(stream) > 0:
        way = np.array(stream) / np.linalg.norm(stream)
        outward = -skin["areas"] / np.maximum(size, 1e-300)[:, None]
        facing = outward @ way
        along = way - facing[:, None] * outward
        gone = facing > SQUARE
        if "shear" in skin and not turning:
            gone |= (np.linalg.norm(along, axis=1) > ALONG) & ((skin["shear"] * along).sum(1) < 0)
        out["left_share"] = float(size[gone].sum() / total)
    return out


def main(where):
    where = Path(where)
    runner = Runner(where)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(Stopped()))
    runner.say(doing="starting")
    try:
        runner.run()
        clean(where)
        prune()
    except Stopped:
        runner.kill()
        clean(where, everything=True)
        runner.say(state="stopped", child=None, why="it was stopped")
    except Exception as exc:        # noqa: BLE001 — whatever it was, the caller is told
        runner.kill()
        words = str(exc) if isinstance(exc, (Failed, cfd_fetch.FetchError)) else f"{type(exc).__name__}: {exc}"
        clean(where, everything=True)
        runner.say(state="failed", child=None, why=words)
        if not isinstance(exc, (Failed, cfd_fetch.FetchError)):
            raise


if __name__ == "__main__":
    main(sys.argv[1])
