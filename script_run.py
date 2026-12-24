"""The `run_code` tool's `file`: a Python file of the project that calls any simulation or measurement
and passes results between them, for what no query does: the agent's own couplings, searches,
corrections and models with memory (docs/sim/script.md).

It is a tool of its own, not marked read-only, because the file is a program with no fence round
it. The script runs in a process of its own (`script_host.py`), the head of a process group, so
that its end is the end of everything it started. Each question it asks comes back
here and is asked as a direct call would be (`llm.measure`, so it takes from the project what a
call takes), on the design, or on a copy rebuilt with other values of `P` in the study's kernel
(`study.py`). Nothing is written to the design and no model is called.

THE ANSWER KEEPS THE HONESTY: what each query named as an estimate, warned of, doubted or could
not measure is carried up, whatever the script did with the numbers. Nothing here checks the
script's own arithmetic, and the answer says so."""
from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import controller_settings
import kernel_client
import llm
import portable
import program_recipe
import project_files
import recipe_runs
import study

HOST = str(Path(__file__).resolve().with_name("script_host.py"))
#: Seconds a script runs unless the call says (`time_limit_s`); there is no most.
TIME_LIMIT = 300.0
#: The calls listed one by one in the answer; all of them are counted.
CALLS_LISTED = 20
ASSUMPTIONS = (
    "the script is the project's own code, run as controllers are: not fenced, and its process is "
    "not a security boundary",
    "`estimates`, `warnings`, `doubts` and `not_measured` are those of the queries it called; "
    "nothing here checks the script's own arithmetic or what it made of them",
)


class _TimeUp(llm.PipelineCancelled):
    pass


#: The kernel's own Python, once it was seen to have numpy and scipy ("" when it has not).
_kernels_python: dict[str, str] = {}


def _with_scipy() -> str:
    """The Python that comes with the CAD kernel, or "" where there is none or it lacks numpy and
    scipy (a FreeCAD of the system's)."""
    exe = kernel_client.find_kernel()
    if exe is None:
        return ""
    if str(exe) not in _kernels_python:
        up = exe.parent.parent
        names = ("python.exe",) if os.name == "nt" else ("python", "python3")
        _kernels_python[str(exe)] = ""
        for folder in (exe.parent, up / "Resources" / "bin", up.parent):
            found = next((folder / n for n in names if (folder / n).is_file()), None)
            if found is None:
                continue
            try:
                tried = subprocess.run([*_command(str(found)), "-c", "import numpy, scipy"],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, timeout=60, **portable.popen_flags())
            except (OSError, subprocess.SubprocessError):
                continue
            if tried.returncode == 0:
                _kernels_python[str(exe)] = str(found)
                break
    return _kernels_python[str(exe)]


def _command(exe: str) -> list[str]:
    # what it compiles is kept with the kernel's settings: never inside FreeCAD.app, which macOS
    # guards, nor beside the project's files
    return [exe, "-I", "-X", f"pycache_prefix={kernel_client.private_home() / 'pycache'}"]


def python(named=None) -> str:
    """The Python that runs a script: the call's (*named*: "server", or a program of the project's),
    `AI_CAD_DYN_PYTHON`, the CAD kernel's own (it has numpy and scipy), else the server's."""
    server = os.environ.get("ATHENA_ENGINE_PYTHON", "").strip() or sys.executable
    if named == "server":
        return server
    if named:
        # not resolved: a virtual environment's Python is a link, and is that by where the link is
        path = Path(str(named)).expanduser()
        if not path.is_absolute():
            path = Path(controller_settings.project_folder() or Path.cwd()) / path
        if not path.is_file():
            raise ValueError(f"`python` {named!r} is not a file ({path}); it is a Python program, e.g. "
                             f"\".venv/bin/python\", or \"server\"")
        return str(path)
    return os.environ.get("AI_CAD_DYN_PYTHON", "").strip() or _with_scipy() or server


_FIGURE = re.compile(r"[-+]?\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?")


class Carried:
    """What the queries said about their own answers, each thing once. A search hears the same
    warning of every variant with other figures in it: the first is kept, and how many followed."""

    def __init__(self):
        self.estimates, self.warnings, self.doubts, self.not_measured = {}, {}, {}, {}

    @staticmethod
    def _add(into, words, tag):
        kept = into.setdefault(_FIGURE.sub("#", words), [words, tag, 0, False])
        if tag != kept[1]:
            kept[2] += 1
        kept[3] = kept[3] or words != kept[0]

    def take(self, answer, tag):
        for name, into in (("estimates", self.estimates), ("guessed", self.estimates),
                           ("warnings", self.warnings), ("doubts", self.doubts),
                           ("set_aside", self.doubts)):
            said = answer.get(name)
            for one in said if isinstance(said, list) else []:
                self._add(into, str(one), tag)
        if answer.get("guessed") is True:           # one figure, its source the answer's
            self._add(self.estimates, str(answer.get("source") or "a figure it names a guess"), tag)
        if answer.get("measured") is False:
            why = answer.get("summary") or "; ".join(map(str, answer.get("reasons") or [])) or "no reason"
            self._add(self.not_measured, str(why)[:600], tag)
        status = str(answer.get("status") or "")
        if status in ("CUT SHORT", "INCOMPLETE", "COARSE STEP"):
            self._add(self.doubts, f"status {status}", tag)
        for name, words in (("settled", "had not settled"), ("complete", "INCOMPLETE")):
            if answer.get(name) is False:
                self._add(self.doubts, words, tag)
        if isinstance(answer.get("convergence"), dict) and answer["convergence"].get("converged") is False \
                and answer["convergence"].get("ran"):
            self._add(self.doubts, "NOT CONVERGED between two grids", tag)

    def answer(self):
        return {name: [f"{words} [{tag}" + (f", and {more} more" if more else "")
                       + (" with other figures" if other else "") + "]"
                       for words, tag, more, other in getattr(self, name).values()]
                for name in ("estimates", "warnings", "doubts", "not_measured")}


class Log:
    """What a script logs, in the answer and, as it is said, in a file under the project's `build/`:
    a call the client gives up has no answer, and the file is there all the same."""

    def __init__(self, path: str, args, seed, design):
        self.rows, self.file, self._handle = [], None, None
        self._opening = {"script": path, "design": design, "args": args, "seed": seed,
                         "began": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self._folder = controller_settings.project_folder()
        self._stem = Path(path).stem

    def add(self, row):
        self.rows.append(row)
        if self._folder is None:
            return
        try:
            if self._handle is None:
                folder = project_files.build_dir(Path(self._folder)) / "run_code"
                folder.mkdir(parents=True, exist_ok=True)
                at = f"{self._stem}-{time.strftime('%Y%m%d-%H%M%S')}"
                for n in range(1000):
                    self.file = folder / f"{at}{f'-{n}' if n else ''}.jsonl"
                    try:
                        self._handle = open(self.file, "x", encoding="utf-8")
                        break
                    except FileExistsError:
                        continue
                self._handle.write(json.dumps(self._opening, default=str) + "\n")
            self._handle.write(json.dumps(row, default=str) + "\n")
            self._handle.flush()
        except (OSError, AttributeError):       # a folder that cannot be written costs only the file
            self._folder, self.file = None, None

    def close(self):
        if self._handle is not None:
            self._handle.close()


class Design:
    """The design a script asks about, and its copies."""

    def __init__(self, run, copies=study.COPIES):
        self.run, self.copies = run, copies
        self._source = None
        self._reading = threading.Lock()

    def source(self):
        with self._reading:
            if self._source is None:
                if self.run is None:
                    raise study.StudyError("there is no open design to make a variant of")
                if self.run.file is None and not self.run.ctx.recipe:
                    # nothing is drawn: a copy is as empty, for what needs no body
                    self._source = ([], {}, "", "")
                    return self._source
                entries, code, note = study._source(self.run)
                materials = getattr(self.run.sess, "materials_plan", None) or {}
                material = recipe_runs._canonical_material(materials.get("material") or "")
                self._source = (entries, program_recipe.params(code), material, note)
            return self._source

    def check(self, values):
        stated = self.source()[1]
        unknown = [n for n in values if n not in stated]
        if unknown:
            have = ", ".join(f"{k} = {v:g}" for k, v in stated.items()) or "none"
            raise study.StudyError(f"`P` states no number {', '.join(map(repr, unknown))}. It states: {have}")
        for name, value in values.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise study.StudyError(f"variant: {name} is {value!r}, not a number")

    def ask(self, query, args, values):
        if values is None:
            return llm.measure(query, **args)
        self.check(values)
        entries, _, material, _ = self.source()
        key = (id(self), json.dumps(values, sort_keys=True))
        with study.on_copy(key, self.copies, id(self)) as copy:
            if copy.holding != key:
                copy.holding = None
                error, _ = study.rebuild(entries, self.run.ctx.plan, material, values)
                if error:
                    return {"measured": False, "status": "NOT MEASURED", "built": False,
                            "summary": f"NOT MEASURED: the design did not build with {values}: {error}"}
                copy.holding = key
            return llm.measure(query, **args)

    def close(self):
        study.let_go(lambda holding: isinstance(holding, tuple) and holding[0] == id(self))


def _one(design, msg):
    """The reply to one question of the script's: {"answer"} or {"raise"}."""
    query, args, values = str(msg.get("query") or "").strip().lower(), msg.get("args") or {}, msg.get("values")
    if query == "script":
        return {"raise": "a script does not start a script: import the file instead"}
    try:
        got = design.ask(query, args, values)
        if isinstance(got, dict):
            got.setdefault("measured", True)        # so a script can always read it
        return {"answer": got}
    except (study.StudyError, program_recipe.ProgramError) as exc:
        return {"raise": str(exc)}
    except llm.PipelineCancelled:
        raise
    except llm.PipelineError as exc:
        return {"answer": {"measured": False, "status": "NOT MEASURED", "error": str(exc),
                           "summary": f"NOT MEASURED: {exc}"}}
    except (TypeError, ValueError) as exc:
        return {"raise": f"{query}: {exc}"}


def _end_group(proc):
    """Stop whatever the script started and left running. Before *proc* is reaped, so that its
    number is still its own."""
    if os.name != "nt":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:                         # nothing is left of it
            pass


def _starter(run_, poll, progress):
    """A function that runs another on a thread of its own, asking as this thread would: the same
    design, kernels and project. The questions of a script with threads are asked at once so; the
    design's own are read off copies of it by the server (`kernel_reads.py`)."""
    placed = [getattr(program_recipe._RESOLVER, k, None) for k in ("fn", "importer", "sections")]
    aimed = llm.active_design(), getattr(kernel_client._local, "kernel", None)
    read_only = getattr(llm._call_hooks, "read_only", False)
    spawn = getattr(run_, "spawn", None)

    def start(fn):
        def asked():
            before = getattr(llm._call_hooks, "poll", None), getattr(llm._call_hooks, "progress", None)
            llm.set_call_hooks(poll, progress)
            try:
                with program_recipe.using_designs(*placed):
                    fn()
            finally:
                llm.set_call_hooks(*before)

        def alone():
            """`asked` where the server carries nothing over to a thread (its speed-ups are off)."""
            design, kernel = aimed
            with llm.read_only_call(read_only), llm.scoped_design(), \
                    kernel_client.using(kernel) if kernel is not None else contextlib.nullcontext():
                llm.use_design(design)
                asked()

        if spawn is None or getattr(spawn, "__name__", "") == "_now":
            threading.Thread(target=alone, name="script-call", daemon=True).start()
        else:
            spawn(asked)

    return start


#: Seconds a script that is stopped has to hand over `result` as it stands.
LAST_WORD = 2.0


def run(design, path: str, args, limit: float, seed: int, exe: str | None = None) -> dict:
    """The script at *path*, to its end or its time limit."""
    began = time.monotonic()
    deadline = began + limit
    exe = exe or python()
    ref = getattr(getattr(design.run, "file", None), "ref", None)
    carried, calls, counts = Carried(), [], {}
    log = Log(path, args, seed, getattr(ref, "rel", None))
    status, result, error, running = "DONE", None, None, {}
    before_poll = getattr(llm._call_hooks, "poll", None)
    progress = getattr(llm._call_hooks, "progress", None)
    over = threading.Event()

    def poll():
        if before_poll is not None:
            before_poll()
        if over.is_set() or time.monotonic() > deadline:
            raise _TimeUp

    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as printed:
        proc = subprocess.Popen([*_command(exe), HOST, path], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=printed, text=True, encoding="utf-8",
                                **({"creationflags": 0x08000000} if os.name == "nt" else
                                   {"start_new_session": True}))
        #: the script's lines, None at their end, and (row, id, reply) of a question answered
        lines = queue.Queue()

        def read():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()

        def send(obj):
            try:
                proc.stdin.write(json.dumps(obj, default=str) + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass                              # its end says why

        start = _starter(design.run, poll, progress)

        def ask(row, msg):
            def asked():
                started = time.monotonic()
                try:
                    reply = _one(design, msg)
                except llm.PipelineCancelled:
                    reply = None                # given up
                except Exception as exc:        # noqa: BLE001 — one question's failure is its answer
                    reply = {"raise": f"{row['query']}: {type(exc).__name__}: {exc}"}
                row["seconds"] = round(time.monotonic() - started, 2)
                lines.put((row, msg.get("id"), reply))

            return asked

        def take(line):
            """One item of `lines`; True when the script has ended."""
            nonlocal status, result, error
            if line is None:
                _end_group(proc)
                status, error = "ERROR", {"error": f"the script's process ended (code {proc.wait()})"}
                return True
            if isinstance(line, tuple):
                row, ident, reply = line
                if reply is None:
                    return False
                running.pop(row["n"], None)
                answer = reply.get("answer")
                if isinstance(answer, dict):
                    carried.take(answer, f"call {row['n']}, {row['query']}")
                    row["measured"] = answer.get("measured") is not False
                    row["summary"] = " ".join(str(answer.get("summary") or "").split())[:160]
                else:
                    row["summary"] = str(reply.get("raise"))[:160]
                calls.append(row)
                send({"id": ident, **reply})
                return False
            msg = json.loads(line)
            if "log" in msg:
                log.add(msg["log"])
                llm.note_progress(f"script: {msg['log'][0]} = {str(msg['log'][1])[:200]}")
            elif "call" in msg:
                query = str(msg.get("query"))
                counts[query] = counts.get(query, 0) + 1
                row = {"n": sum(counts.values()), "query": query, "at": msg.get("values")}
                running[row["n"]] = row
                llm.note_progress(f"script: call {row['n']}, {query}")
                start(ask(row, msg))
            elif "done" in msg:
                result = msg["done"]
                return True
            else:
                status, error, result = "ERROR", msg, msg.pop("so_far", None)
                return True
            return False

        try:
            llm.set_call_hooks(poll, progress)
            send({"args": args, "seed": seed, "limit": limit})
            while True:
                llm.raise_if_cancelled()
                try:
                    if take(lines.get(timeout=0.25)):
                        break
                except queue.Empty:
                    continue
        except _TimeUp:
            status = "STOPPED"
            over.set()
            llm.set_call_hooks(before_poll, progress)
            send({"stop": True})
            last = time.monotonic() + LAST_WORD
            while time.monotonic() < last:
                llm.raise_if_cancelled()
                try:
                    line = lines.get(timeout=0.1)
                except queue.Empty:
                    continue
                msg = json.loads(line) if isinstance(line, str) else {}
                if "log" in msg:
                    log.add(msg["log"])
                if line is None or "done" in msg or "error" in msg:
                    result = msg.get("done", msg.get("so_far"))
                    break
        finally:
            over.set()
            llm.set_call_hooks(before_poll, progress)
            log.close()
            if proc.returncode is None:
                _end_group(proc)
                proc.kill()
                proc.wait()
            for pipe in (proc.stdin, proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
        printed.seek(0)
        said = printed.read()[-2000:]
    out = {"measured": status == "DONE", "status": status, "result": result, "log": log.rows,
           "queries": counts, "calls": calls[-CALLS_LISTED:], **carried.answer(),
           "seconds": round(time.monotonic() - began, 2), "python": exe,
           "assumptions": list(ASSUMPTIONS)}
    if log.file:
        out["log_file"] = str(log.file)
    if error:
        out["error"] = error
    if said:
        out["printed"] = said
    head = [f"{status}: {sum(counts.values())} queries in {out['seconds']:g} s"
            + (f" ({', '.join(f'{k} x{v}' for k, v in counts.items())})" if counts else "")]
    if status == "STOPPED":
        given_up = ", ".join(f"{n} ({row['query']})" for n, row in list(running.items())[:5])
        head.append(f"the {limit:g} s limit passed (`time_limit_s` raises it); what was logged and "
                    f"the calls that finished are kept, "
                    + ("and `result` is as the script had set it by then" if result is not None else
                       "and the script had set no `result`")
                    + (f"; given up: call {given_up}" if running else ""))
    if error:
        where = f" at line {error['line']}: {error.get('code')}" if error.get("line") else ""
        head.append(f"ERROR{where}: {error.get('error')}")
    if result is not None:
        head.append("result " + json.dumps(result, default=str, separators=(",", ":"))[:900])
    lost = sum(row[2] + 1 for row in carried.not_measured.values())
    if lost > 1:
        head.append(f"{lost} of {sum(counts.values())} queries were NOT MEASURED")
    for name, words in (("not_measured", "NOT MEASURED in a call"), ("doubts", "DOUBT from a call")):
        if out[name]:
            head.append(f"{len(out[name])} {words}: " + " | ".join(out[name][:3]))
    if out["estimates"]:
        head.append(f"rests on {len(out['estimates'])} estimate(s), see `estimates`")
    out["summary"] = ". ".join(head)
    return out


def answer(run_, given: dict) -> dict:
    """The answer as data for `run_code`'s arguments. Raises ValueError for a call
    that cannot be run as written."""
    takes = ("file", "args", "time_limit_s", "seed", "python", "copies")
    stray = sorted(set(given) - set(takes))
    if stray:
        raise ValueError(f"`run_code` has no argument {stray[0]!r}; it takes {', '.join(takes)}")
    path = controller_settings.project_file(given.get("file"), "file")
    limit = given.get("time_limit_s")
    limit = TIME_LIMIT if limit is None else float(limit)
    if not limit > 0:
        raise ValueError("`time_limit_s` is more than 0")
    copies = given.get("copies")
    copies = study.COPIES if copies is None else int(copies)
    if copies < 1:
        raise ValueError("`copies` is 1 or more")
    exe = python(given.get("python"))
    design = Design(run_, copies)
    try:
        out = run(design, path, given.get("args"), limit, int(given.get("seed") or 0), exe)
    finally:
        design.close()
    if design._source and design._source[3]:
        out["warnings"].insert(0, design._source[3].strip())
    return out


def handle(run_, given: dict, *, text) -> tuple[str, bool]:
    """For one agent run (`one_agent._Run.run_code`); *text* writes an answer for the model."""
    try:
        out = answer(run_, given)
    except (TypeError, ValueError) as exc:
        return f"No script run: {exc}.", True
    return text(out), False
