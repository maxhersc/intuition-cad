"""A small pool of kernel processes, and a fork of a design into one of them.

FRONTIER.md §6.6 (MAX-30). Every bridge call in `llm.py` goes to the one
`kernel_client.shared()` kernel, one request at a time behind its lock. That is
right for a person's turn and wrong for work that is independent: two variants
of a feature, a proposal built on a copy of the part while the user keeps
editing. This module is the other half: more kernels, each its own process
with its own settings folder, autosave path and render files, and a way to
copy a design into one of them.

NOTHING HERE IS ON THE DEFAULT PATH. `kernel_client.shared()` and every bridge
function are as they were; a `Pool` starts no process until `fork` is called,
and `shared()` is never touched except as the source a fork copies FROM. No
model, no pipeline: just `Kernel` objects.

  pool = KernelPool()                 # size from AI_CAD_KERNEL_POOL, default 3
  member = pool.fork("my-design")     # a copy of that design, in its own process
  member.request("execute_script", design="my-design", script=...)
  pool.release(member)                # back to the pool; its copy is closed
  pool.shutdown()                     # every process stopped, folders removed

A fork is a COPY. The source writes the design out with `save_document`; the
member opens that file with `open_document` under the same design id, so a
request to the member names the design exactly as one to the source does.
Nothing the member does reaches the source, because they share no process and
no file. A fork that fails (the source cannot save, the member cannot open)
puts the member back and changes nothing in the source's designs.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import kernel_client
from kernel_client import Kernel, KernelError

DEFAULT_SIZE = 3
#: What the MCP server's own pool holds (`home`): one kernel per design being
#: worked on, so more than a fork tree's three. A FreeCAD kernel is a few
#: hundred megabytes; past the cap designs SHARE a kernel (see `home`).
SERVER_SIZE = 5
SIZE_ENV = "AI_CAD_KERNEL_POOL"


class PoolFull(KernelError):
    """Every member is in use and the pool is at its cap."""


def pool_size() -> int:
    """The cap on members: AI_CAD_KERNEL_POOL, else 3; never below 1."""
    try:
        return max(1, int(os.environ.get("AI_CAD_KERNEL_POOL", "") or DEFAULT_SIZE))
    except ValueError:
        return DEFAULT_SIZE


def server_pool_size() -> int:
    """The cap on the MCP server's pool: AI_CAD_KERNEL_POOL, else 5."""
    try:
        return max(1, int(os.environ.get(SIZE_ENV, "") or SERVER_SIZE))
    except ValueError:
        return SERVER_SIZE


class Member(Kernel):
    """A `Kernel` that owns a folder: settings, autosave and render files."""

    def __init__(self, folder: Path, executable: Path | None = None):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(executable=executable,
                         autosave=folder / "design.FCStd",
                         log_path=folder / "kernel.log",
                         home=folder / "home", store=folder / "store")
        self.folder = folder
        #: The designs this member currently holds as a fork.
        self.designs: set[str] = set()

    def render_paths(self) -> dict:
        """The `render` field for an execute_script on this member, so its
        pictures never overwrite the source's (or another member's)."""
        return {"iso": str(self.folder / "render.png"),
                **{view: str(self.folder / f"render_{view}.png")
                   for view in ("front", "right", "top")}}

    def pid(self) -> int | None:
        return self.proc.pid if self.running() else None


class KernelPool:
    """Up to *size* kernel processes, started when first needed."""

    def __init__(self, size: int | None = None, root: Path | None = None,
                 source=None, executable: Path | None = None):
        self.size = pool_size() if size is None else max(1, int(size))
        self.executable = executable
        self._source = source            # None: kernel_client.shared()
        self._own_root = root is None
        self.root = Path(root) if root is not None else Path(
            tempfile.mkdtemp(prefix=f"athena-pool-{os.getpid()}-"))
        self.root.mkdir(parents=True, exist_ok=True)
        self._members: list[Member] = []
        self._free: list[Member] = []
        self._homes: dict[str, Member] = {}
        self._cond = threading.Condition()
        self._closed = False
        atexit.register(self.shutdown)

    # ── members ─────────────────────────────────────────────────────────────

    def members(self) -> list[Member]:
        return list(self._members)

    def pids(self) -> list[int]:
        return [m.pid() for m in self._members if m.pid()]

    def _take(self, wait: float) -> Member:
        deadline = time.monotonic() + wait
        with self._cond:
            while True:
                if self._closed:
                    raise KernelError("the kernel pool was shut down")
                if self._free:
                    return self._free.pop()
                if len(self._members) < self.size:
                    member = Member(self.root / f"k{len(self._members)}",
                                    self.executable)
                    self._members.append(member)
                    return member        # started by the caller, outside the lock
                left = deadline - time.monotonic()
                if left <= 0:
                    raise PoolFull(f"all {self.size} pool kernels are in use "
                                   f"(AI_CAD_KERNEL_POOL raises the cap)")
                self._cond.wait(left)

    def release(self, member: Member) -> None:
        """Give *member* back. Its forked designs are closed so the next fork
        starts from nothing of this one's; a member that cannot be cleaned
        (dead, or the close fails) is stopped and will start fresh."""
        clean = member.running()
        if clean:
            try:
                for design in list(member.designs):
                    member.request("close_document", design=design, timeout=30)
            except Exception:
                clean = False
        member.designs.clear()
        member.recovery.clear()
        if not clean:
            member.stop()
        with self._cond:
            if not self._closed and member in self._members:
                self._free.append(member)
            self._cond.notify()

    # ── a kernel for a design ───────────────────────────────────────────────

    def home(self, design: str) -> Member:
        """The kernel *design* lives in, for as long as this pool does.

        ENGINEERING_MCP.md section 6: ONE KERNEL PROCESS RUNS ONE REQUEST AT A
        TIME (`Kernel.request` holds the process's lock for the whole
        request), so two designs that must be worked on at once need two
        processes. A design is given a member the first time it is named and
        keeps it, so its document is never copied or moved. Members are made
        as designs arrive, up to the cap; past the cap a new design SHARES the
        member holding the fewest designs. Sharing is correct and not fast:
        every request names its design, so nothing mixes, and requests to one
        member wait in line behind its lock. A member is started before it is
        returned. Nothing here touches the shared kernel or a fork.
        """
        with self._cond:
            if self._closed:
                raise KernelError("the kernel pool was shut down")
            member = self._homes.get(design)
            if member is None:
                if len(self._members) < self.size:
                    member = Member(self.root / f"k{len(self._members)}",
                                    self.executable)
                    self._members.append(member)
                else:
                    member = min(self._members, key=lambda m: len(m.designs))
                member.designs.add(design)
                self._homes[design] = member
        with member._lock:                 # two designs sharing a member start it once
            member.start()
        return member

    def shared_homes(self) -> dict[str, list[str]]:
        """Which designs live in which member (`k0`...), for what says so."""
        out: dict[str, list[str]] = {}
        for design, member in self._homes.items():
            out.setdefault(member.folder.name, []).append(design)
        return out

    # ── fork ────────────────────────────────────────────────────────────────

    def fork(self, design: str | None = None, *, wait: float = 0.0,
             source: Kernel | None = None) -> Member:
        """A pool member holding a copy of *design* as the source holds it now.

        The copy is opened under the same design id (`None`: the source's
        active design, copied under the id `"fork"`). *wait* seconds may be
        spent waiting for a member to be free; past that, `PoolFull`.
        *source* is the kernel to copy FROM (default: the pool's source, the
        shared kernel); the agent tree passes the member a section lead built
        in, so a sub-lead's workers copy the section as it stands.
        Raises `KernelError` if the source holds no such design, cannot save the design or the member
        cannot open it; in both cases the member goes back, the source's designs
        are as they were, and no half-made fork is left behind.
        """
        source = source or self._source or kernel_client.shared()
        name = design or "fork"
        member = self._take(wait)
        try:
            member.start()
            path = member.folder / f"fork-{name.replace(os.sep, '_')}.FCStd"
            self._save_copy(source, design, path)
            fields = {"design": name}
            reply = member.request("open_document", path=str(path),
                                   timeout=120, **fields)
            if reply.get("status") != "success":
                raise KernelError(f"the pool kernel could not open the copy of "
                                  f"{name!r}: {reply.get('error')}")
            # Until a script succeeds there is no autosave to recover from,
            # and a kernel that dies must come back holding the COPY.
            member.recovery[name] = str(path)
            member.designs.add(name)
            return member
        except BaseException:
            self.release(member)
            raise

    @staticmethod
    def _save_copy(source: Kernel, design: str | None, path: Path) -> None:
        """Write *design* as the source holds it to *path*, leaving the source's
        active design as it was (naming a design activates it)."""
        held = source.request("designs", timeout=30)
        before = held.get("active")
        if design and design not in held.get("open", []) + held.get("saved", []):
            raise KernelError(f"the kernel holds no design called {design!r} "
                              f"to copy")
        fields = {"design": design} if design else {}
        reply = source.request("save_document", path=str(path), timeout=120,
                               **fields)
        if before and design and before != design:
            source.request("get_state", design=before, timeout=30)
        if reply.get("status") != "success" or not Path(path).exists():
            raise KernelError(f"could not copy design {design!r}: "
                              f"{reply.get('error') or 'no file was written'}")

    # ── shutdown ────────────────────────────────────────────────────────────

    def shutdown(self) -> None:
        """Stop every member and remove the pool's folder. Safe to repeat."""
        with self._cond:
            self._closed = True
            members, self._members, self._free = self._members, [], []
            self._cond.notify_all()
        for member in members:
            member.stop()
        if self._own_root:
            shutil.rmtree(self.root, ignore_errors=True)
        try:
            atexit.unregister(self.shutdown)
        except Exception:
            pass
