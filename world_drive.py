"""A person driving a design in one of the project's worlds, from the design page.

The engine is `motion`'s own (`dyn_engine.py`), with the same world file, controller and
figures; here it keeps to the wall clock, takes the person's inputs from a pipe and says
where everything is about sixty times a second. The page's server starts it itself, so a
drive of minutes holds up no kernel and no agent.

When it ends, what the person did is kept in `build/page/<design>.drive.json`, and the same
run can be made again, by the agent or a test, with `world: {"file": ..., "inputs":
"build/page/<design>.drive.json"}`."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import portable

#: A page that asked nothing for this long has gone away.
AWAY_S = 6.0
#: How long the engine has to write what it came to, once told to stop.
END_S = 15.0


class Drive:
    """One drive: the engine's process, the newest frame it said and what it came to."""

    def __init__(self, ready: dict, world: str, design: str, keep: Path | None = None):
        request = ready["request"]
        # the run keeps every step, so it has an end: the world's `drive_s`
        request["run"]["duration_s"] = request["run"]["world"]["limits"]["drive_s"]
        self.world, self.design, self.keep = world, design, keep
        self.sent = request["run"]["world"]
        self.told = self.frame = self.done = None
        self.count = 0
        self._news = threading.Condition()
        self._asked = time.monotonic()
        self._work = tempfile.mkdtemp(prefix="athena-drive-")
        req, self._answer = (os.path.join(self._work, n) for n in ("request.json", "answer.json"))
        with open(req, "w", encoding="utf-8") as fh:
            json.dump(request, fh)
        self._errors = open(os.path.join(self._work, "errors.txt"), "w+b")
        self._proc = subprocess.Popen(
            [ready["python"], "-I", ready["engine"], req, self._answer], cwd=self._work,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._errors, text=True, encoding="utf-8",
            **portable.popen_flags())
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _listen(self):
        for line in self._proc.stdout:
            try:
                got = json.loads(line)
            except ValueError:
                continue
            with self._news:
                if "told" in got:
                    self.told = got["told"]
                elif "t" in got:
                    self.frame, self.count = got, self.count + 1
                self._news.notify_all()
        self._proc.wait()
        done = self._came_to()
        with self._news:
            self.done = done
            self._news.notify_all()
        self._errors.close()
        with contextlib.suppress(OSError):
            self._proc.stdin.close()
        shutil.rmtree(self._work, ignore_errors=True)

    def _watch(self):
        while self.done is None:
            if time.monotonic() - self._asked > AWAY_S and self.told is not None:
                self.stop()
                return
            time.sleep(0.5)

    def _came_to(self) -> dict:
        """What the engine wrote, kept for the agent and told to the page."""
        try:
            with open(self._answer, encoding="utf-8") as fh:
                got = json.load(fh)
        except (OSError, ValueError):
            self._errors.seek(0)
            last = self._errors.read().decode("utf-8", "replace").strip().splitlines()[-1:]
            return {"error": "the engine stopped without an answer" + (f": {last[0]}" if last else "")}
        if got.get("error"):
            where = got.get("world_error") or {}
            return {"error": got["error"], **({"where": where} if where else {})}
        world = got["world"]
        out = {"world": self.world, "design": self.design, "args": self.sent.get("args") or {},
               "seed": self.sent.get("seed", 0), "seconds": got["duration_s"],
               "checks": world["checks"], "results": world["results"], "ended": world["ended"],
               "behind_s": world.get("slow") or 0.0, "cut_short": got.get("cut_short"),
               "error": (world.get("error") or {}).get("error")}
        if self.keep is not None:
            with contextlib.suppress(OSError):
                self.keep.parent.mkdir(parents=True, exist_ok=True)
                part = self.keep.with_suffix(".part")
                part.write_text(json.dumps({**out, "inputs": got["series"]["world"]["traces"]}, indent=1),
                                encoding="utf-8")
                portable.replace(part, self.keep)
                out["kept"] = self.keep.name
        return out

    def _tell(self, row):
        try:
            self._proc.stdin.write(json.dumps(row) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError):
            pass                                 # it has ended; `done` says how

    def go(self, inputs=None, after=0, wait_s=0.05) -> dict:
        """Pass on the person's *inputs*, and say the newest frame past number *after*."""
        self._asked = time.monotonic()
        if isinstance(inputs, dict) and inputs:
            self._tell({"inputs": inputs})
        with self._news:
            self._news.wait_for(lambda: self.count > after or self.done is not None, wait_s)
            return {"n": self.count, "frame": self.frame if self.count > after else None, "done": self.done,
                    "ready": self.told is not None}

    def stop(self) -> dict | None:
        """End it and give what it came to."""
        self._tell({"stop": True})
        with self._news:
            self._news.wait_for(lambda: self.done is not None, END_S if self.told is not None else 0.1)
        if self.done is None:
            self._proc.kill()
            with self._news:
                self._news.wait_for(lambda: self.done is not None, 5)
        return self.done
