"""A person driving a design in one of the project's worlds, from the design page.

The engine is `motion`'s own (`dyn_engine.py`), with the same world file, controller and
figures; here it keeps to the wall clock, takes the person's inputs from a pipe and says
where everything is about sixty times a second. The page's server starts it itself, so a
drive of minutes holds up no agent.

When it ends, what the person did is kept in `build/page/<design>.drive.json`, and the same
run can be made again, by the agent or a test, with `world: {"file": ..., "inputs":
"build/page/<design>.drive.json"}`."""
from __future__ import annotations

import contextlib
import json
import secrets
import socket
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

    def __init__(self, run, world: str, design: str, keep: Path | None = None, args=None):
        """*run*({port, token}) asks the kernel for the run and gives its answer when it has ended; the
        engine comes to that port and is spoken with there."""
        self.world, self.design, self.keep, self.sent = world, design, keep, args or {}
        self.told = self.frame = self.done = self._to = None
        self.count = self._taken = 0
        self._news = threading.Condition()
        self._asked = time.monotonic()
        self._answer, self._given_up = None, False
        self._door = socket.create_server(("127.0.0.1", 0))
        self._door.settimeout(0.5)
        self._at = {"port": self._door.getsockname()[1], "token": secrets.token_hex(16)}
        threading.Thread(target=self._run, args=(run,), daemon=True).start()
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _run(self, run):
        try:
            got = run(self._at)
        except Exception as exc:                # said on the page
            got = {"summary": str(exc)}
        with self._news:
            if self._answer is None:            # it ended before the engine had anything to say
                self._answer = {"error": got.get("summary") or "the engine stopped without an answer"}
            self._given_up = True
            self._news.notify_all()

    def _meet(self):
        """The engine, once it has come and said the token; None when it never will."""
        while not self._given_up:
            try:
                to, _ = self._door.accept()
            except TimeoutError:
                continue
            to.settimeout(10)
            source = to.makefile("r", encoding="utf-8")
            with contextlib.suppress(OSError, ValueError):
                if secrets.compare_digest(str(json.loads(source.readline()).get("token")), self._at["token"]):
                    to.settimeout(None)
                    self._to = to
                    return source
            to.close()
        return None

    def _listen(self):
        source = self._meet()
        self._door.close()
        with contextlib.suppress(OSError):
            for line in source or ():
                try:
                    got = json.loads(line)
                except ValueError:
                    continue
                with self._news:
                    if "told" in got:
                        self.told = got["told"]
                    elif "answer" in got:
                        self._answer = got["answer"]
                    elif "t" in got:
                        # (a picture a slow page has not asked for yet goes with the next)
                        late = (self.frame or {}).get("pictures") if self.count > self._taken else None
                        if late:
                            got["pictures"] = {**late, **(got.get("pictures") or {})}
                        self.frame, self.count = got, self.count + 1
                    self._news.notify_all()
        with self._news:                        # the kernel's own answer, or what stopped it
            self._news.wait_for(lambda: self._answer is not None, 60)
            answer = self._answer or {"error": "the engine stopped without an answer"}
        done = self._came_to(answer)
        with self._news:
            self.done = done
            self._news.notify_all()
        if self._to is not None:
            with contextlib.suppress(OSError):
                self._to.close()

    def _watch(self):
        while self.done is None:
            if time.monotonic() - self._asked > AWAY_S and self.told is not None:
                self.stop()
                return
            time.sleep(0.5)

    def _came_to(self, got) -> dict:
        """What the engine answered, kept for the agent and told to the page."""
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
            self._to.sendall((json.dumps(row) + "\n").encode("utf-8"))
        except (OSError, AttributeError):
            pass                                 # it has ended; `done` says how

    def go(self, inputs=None, after=0, wait_s=0.05) -> dict:
        """Pass on the person's *inputs*, and say the newest frame past number *after*."""
        self._asked = time.monotonic()
        if isinstance(inputs, dict) and inputs:
            self._tell({"inputs": inputs})
        with self._news:
            self._news.wait_for(lambda: self.count > after or self.done is not None, wait_s)
            new, self._taken = self.count > after, self.count
            return {"n": self.count, "frame": self.frame if new else None, "done": self.done,
                    "ready": self.told is not None}

    def stop(self) -> dict | None:
        """End it and give what it came to."""
        self._tell({"stop": True})
        with self._news:
            self._news.wait_for(lambda: self.done is not None, END_S if self.told is not None else 0.1)
            if self.done is None:               # one that does not stop: hung up on, it ends by itself
                self._given_up = True
                self._answer = self._answer or {"error": "it was stopped before it had begun"}
                with contextlib.suppress(OSError, AttributeError):
                    self._to.shutdown(socket.SHUT_RDWR)
                self._news.notify_all()
                self._news.wait_for(lambda: self.done is not None, 5)
        return self.done
