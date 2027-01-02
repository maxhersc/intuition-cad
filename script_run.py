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

import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import acceptance
import controller_settings
import files_read
import llm
import program_recipe
import recipe_runs
import study

HOST = str(Path(__file__).resolve().with_name("script_host.py"))
#: Seconds a script runs unless the call says (`time_limit_s`); there is no most.
TIME_LIMIT = 300.0
#: The calls listed one by one in the answer; all of them are counted.
CALLS_LISTED = 40
#: Characters kept of what it printed; the answer says when that is not all.
PRINTED = 4000
ASSUMPTIONS = (
    "the script is the project's own code, run as controllers are: not fenced, and its process is "
    "not a security boundary",
    "`estimates`, `warnings`, `doubts` and `not_measured` are those of the queries it called; "
    "nothing here checks the script's own arithmetic or what it made of them",
)
#: Said of a check the script passed on queries that were in doubt.
DOUBTED = ("queries before it were in doubt or NOT MEASURED: {}. `check(..., despite=\"why\")` says why that "
           "does not bear on it")


class _TimeUp(Exception):
    pass


def python() -> str:
    return (os.environ.get("AI_CAD_DYN_PYTHON", "").strip()
            or os.environ.get("ATHENA_ENGINE_PYTHON", "").strip() or sys.executable)


class Carried:
    """What the queries said about their own answers, each thing once."""

    def __init__(self):
        self.estimates, self.warnings, self.doubts, self.not_measured = {}, {}, {}, {}

    def take(self, answer, tag):
        for name, said in acceptance.said_of_itself(answer).items():
            for one in said:
                getattr(self, name).setdefault(one, tag)

    def in_doubt(self):
        """What a check made now would rest on without saying so."""
        return [f"{words[:160]} [{tag}]" for kind in (self.not_measured, self.doubts) for words, tag in kind.items()]

    def answer(self):
        return {name: [f"{words} [{tag}]" for words, tag in getattr(self, name).items()]
                for name in ("estimates", "warnings", "doubts", "not_measured")}


class Design:
    """The design a script asks about, and its copies."""

    def __init__(self, run):
        self.run = run
        self._source = None
        self.built = None

    def source(self):
        if self._source is None:
            if self.run is None:
                raise study.StudyError("there is no open design to make a variant of")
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
        with study._lock, study.on_copy():
            if study.holding != key:
                error, _ = study.rebuild(entries, self.run.ctx.plan, material, values)
                if error:
                    return {"measured": False, "status": "NOT MEASURED",
                            "summary": f"NOT MEASURED: the design did not build with {values}: {error}"}
                study.holding = key
                self.built = key
            return llm.measure(query, **args)

    def close(self):
        if self.built is not None and study.holding and study.holding[0] == id(self):
            with study._lock, study.on_copy():
                study.close_copy()


def _one(design, msg):
    """The reply to one question of the script's: {"answer"} or {"raise"}."""
    query, args, values = str(msg.get("query") or "").strip().lower(), msg.get("args") or {}, msg.get("values")
    if query in ("script", "run_code"):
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


def _watchable(run_, view):
    """What the script's `show` gave, kept for the design page (`athena_mcp._keep_sim_views`)."""
    listed = ((llm.get_fusion_state() or {}).get("state") or {}).get("bodies") or []
    moved = view["frames"]["parts"]
    view["bodies"] = {b["name"]: b["name"] if b["name"] in moved else b.get("component")
                      for b in listed if b["name"] in moved or b.get("component") in moved}
    run_.shown = view


def _end_group(proc):
    """Stop whatever the script started and left running. Before *proc* is reaped, so that its
    number is still its own."""
    if os.name != "nt":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:                         # nothing is left of it
            pass


def run(design, path: str, args, limit: float, seed: int, command=None, own_python=None, read=()) -> dict:
    """The script at *path* (or the program *command*, which speaks the lines `script_host` does, on its own
    stdin and stdout), to its end or its time limit."""
    began = time.monotonic()
    deadline = began + limit
    carried, log, calls, counts = Carried(), [], [], {}
    status, result, error, running = "DONE", None, None, None
    showed, checks, files = None, {}, {}
    environ = dict(os.environ)
    before_poll = getattr(llm._call_hooks, "poll", None)
    progress = getattr(llm._call_hooks, "progress", None)

    def poll():
        if before_poll is not None:
            before_poll()
        if time.monotonic() > deadline:
            raise _TimeUp

    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as printed, \
            files_read.heard(environ) as heard:
        for one in read:
            files_read.say(one, environ)
        proc = subprocess.Popen(command or [own_python or python(), "-I", HOST, path], stdin=subprocess.PIPE, env=environ,
                                cwd=(controller_settings.project_folder() or None) if command else None,
                                stdout=subprocess.PIPE, stderr=printed, text=True, encoding="utf-8",
                                **({"creationflags": 0x08000000} if os.name == "nt" else
                                   {"start_new_session": True}))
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

        try:
            llm.set_call_hooks(poll, progress)
            send({"args": args, "seed": seed, "project": str(controller_settings.project_folder() or os.getcwd())})
            while True:
                llm.raise_if_cancelled()
                try:
                    line = lines.get(timeout=0.25)
                except queue.Empty:
                    continue
                if line is None:
                    _end_group(proc)
                    code = proc.wait()
                    if not command or code:       # (a program that says nothing more has simply ended)
                        status, error = "ERROR", {"error": f"the script's process ended (code {code})"}
                    break
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:                # a program's own output
                    printed.write(line)
                    continue
                if "log" in msg:
                    log.append(msg["log"])
                    llm.note_progress(f"script: {msg['log'][0]} = {str(msg['log'][1])[:200]}")
                elif "show" in msg:
                    if design.run is not None:
                        _watchable(design.run, msg["show"])
                        showed = msg["show"]
                elif "check" in msg:
                    row = dict(msg["check"], t_s=round(time.monotonic() - began, 2))
                    if row["ok"] and not row.get("despite") and carried.in_doubt():
                        row.update(ok=None, why=DOUBTED.format(" | ".join(carried.in_doubt()[:3])))
                    acceptance.keep_check(checks, row)
                elif "call" in msg:
                    n = sum(counts.values()) + 1
                    query = str(msg.get("query"))
                    running = {"n": n, "query": query, "at": msg.get("values")}
                    llm.note_progress(f"script: call {n}, {query}")
                    started = time.monotonic()
                    reply = _one(design, msg)
                    answer = reply.get("answer")
                    counts[query] = counts.get(query, 0) + 1
                    running["seconds"] = round(time.monotonic() - started, 2)
                    if isinstance(answer, dict):
                        files.update(answer.get("files_read") or {})
                        carried.take(answer, f"call {n}, {query}")
                        running["measured"] = answer.get("measured") is not False
                        running["summary"] = " ".join(str(answer.get("summary") or "").split())[:160]
                    else:
                        running["summary"] = str(reply.get("raise"))[:160]
                    calls.append(running)
                    running = None
                    send(reply)
                elif "done" in msg:
                    result = msg["done"]
                    break
                else:
                    status, error = "ERROR", msg
                    break
        except _TimeUp:
            status = "STOPPED"
        finally:
            llm.set_call_hooks(before_poll, progress)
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
        said = printed.read()
        files.update(files_read.marks(heard))
    out = {"measured": status == "DONE", "status": status, "result": result, "log": log,
           "queries": counts, "calls": calls[-CALLS_LISTED:],
           **({"calls_not_listed": len(calls) - CALLS_LISTED} if len(calls) > CALLS_LISTED else {}), **carried.answer(),
           "seconds": round(time.monotonic() - began, 2), "assumptions": list(ASSUMPTIONS)}
    if error:
        out["error"] = error
    if files:
        out["files_read"] = files
    if said:
        out["printed"] = (f"(the last {PRINTED:,} of {len(said):,} characters; `log` keeps what matters) "
                          if len(said) > PRINTED else "") + said[-PRINTED:]
    if checks:
        for row in checks.values():
            if status != "DONE" and row["ok"]:
                row.update(ok=None, why="the script did not finish, so that it held until then does not show it holds")
        out["checks"] = [acceptance.verdict_row(row) for row in checks.values()]
    if showed:                                    # the page shows what was judged too
        given = {c["name"] for c in showed["checks"]}
        showed["checks"] += [c for c in out.get("checks", []) if c["name"] not in given]
    head = [f"{status}: {sum(counts.values())} queries in {out['seconds']:g} s"
            + (f" ({', '.join(f'{k} x{v}' for k, v in counts.items())})" if counts else "")]
    if status == "STOPPED":
        out["status"] = "STOPPED"
        head.append(f"the {limit:g} s limit passed (`time_limit_s` raises it); what was logged and "
                    f"the calls that finished are kept, and `result` is not"
                    + (f"; call {running['n']} ({running['query']}) was given up and the kernel may "
                       f"still be working on it" if running else ""))
    if error:
        where = f" at line {error['line']}: {error.get('code')}" if error.get("line") else ""
        head.append(f"ERROR{where}: {error.get('error')}")
    head += [acceptance.check_words(c) for c in
             sorted(out.get("checks", []), key=lambda c: c["verdict"] != "FAIL")]
    if result is not None:
        head.append("result " + json.dumps(result, default=str, separators=(",", ":"))[:900])
    for name, words in (("not_measured", "NOT MEASURED in a call"), ("doubts", "DOUBT from a call")):
        if out[name]:
            head.append(f"{len(out[name])} {words}: " + " | ".join(out[name][:3]))
    if showed:
        out["shown"] = ("what it gave `show` can be watched on the design page (`page`, Run): a picture of the "
                        "script's own numbers, not a simulation of this harness")
        head.append(out["shown"])
    if out["estimates"]:
        head.append(f"rests on {len(out['estimates'])} estimate(s), see `estimates`")
    out["summary"] = ". ".join(head)
    return out


def answer(run_, given: dict) -> dict:
    """The answer as data for `run_code`'s arguments. Raises ValueError for a call
    that cannot be run as written."""
    stray = sorted(set(given) - {"file", "command", "python", "args", "time_limit_s", "seed"})
    if stray:
        raise ValueError(f"`run_code` has no argument {stray[0]!r}; it takes file or command, python, args, "
                         f"time_limit_s, seed")
    command, read, folder = given.get("command"), (), controller_settings.project_folder()
    if command is not None:
        if given.get("file") or not isinstance(command, list) or not command \
                or not all(isinstance(c, str) for c in command):
            raise ValueError('`command` is a program and its arguments, in place of `file`, e.g. ["node", "sim.js"]')
        command, read = controller_settings.program(command, folder)
        path = ""
    else:
        path = controller_settings.project_file(given.get("file"), "file")
    own = controller_settings.interpreter(given["python"], folder) if given.get("python") else None
    limit = given.get("time_limit_s")
    limit = TIME_LIMIT if limit is None else float(limit)
    if not limit > 0:
        raise ValueError("`time_limit_s` is more than 0")
    design = Design(run_)
    try:
        out = run(design, path, given.get("args"), limit, int(given.get("seed") or 0),
                  command, own, read)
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
