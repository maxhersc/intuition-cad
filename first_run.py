"""`intuition-cad try` (and `python3 athena_mcp.py try`): the first-run check.

Does what a client does, end to end, on a sample part, so a person can see the
server work before they ask their own model for anything:

  1. the CAD kernel is found, or downloaded first (`kernel_fetch`, as an
     installed `install` does; `--no-kernel` says how instead);
  2. a project folder is laid out and the bundled sample design (`SAMPLE`, a
     60 x 30 x 40 mm angle bracket with two 5.5 mm holes, a design program as
     a person's `parts/bracket.py` would be) is written into it;
  3. the REAL server is started over stdio in that folder, exactly as a client
     starts it (this Python on `athena_mcp.py serve` from a checkout,
     `python -m intuition_cad serve` installed), and spoken to in JSON-RPC:
     `initialize`, `tools/list`, `build`, `accept` (three measurable items:
     two through-holes, 60 mm long, walls of at least 3 mm), `check`,
     `render`, and `export` (the STEP, under the project's `build/export/`);
  4. the server's stdin is closed, which ends the run, and the server must
     stop;
  5. it says in plain words what happened, how long each step took, and where
     the files are.

Nothing here calls a model, and nothing outside the project folder (and the
kernel's own support folder) is written. Every step has a time limit; a step
that fails or runs out of time is said, with the server's own words, and the
command exits 1.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import paths

ROOT = Path(__file__).resolve().parent
INSTALLED = paths.is_installed(ROOT)
#: The name the server registers under (`athena_mcp_cli.NAME`).
NAME = "intuition-cad" if INSTALLED else "athena"

#: The bundled sample: a design program, as a person's `parts/<name>.py` is.
SAMPLE_NAME = "bracket"
SAMPLE = '''"""An angle bracket: a 60 x 30 mm base, a 40 mm wall, two 5.5 mm holes
for M5 screws. Intuition CAD's first-run sample (`intuition-cad try`).
Change a number in P and `build` it again."""
P = {"w": 60, "d": 30, "t": 5, "h": 40, "hole_d": 5.5, "hole_in": 15, "r": 1}

base = Part.makeBox(P["w"], P["d"], P["t"])
wall = Part.makeBox(P["w"], P["t"], P["h"])
shape = base.fuse(wall).removeSplitter()
for x in (P["hole_in"], P["w"] - P["hole_in"]):
    shape = hole(shape, at=(x, (P["d"] + P["t"]) / 2, P["t"]), d=P["hole_d"])
shape = round_edges(shape, P["r"])
add_body("Bracket", shape)
ops.set_material("PLA", ["Bracket"])
'''

#: What `check` measures on it: items the harness measures, with numbers.
ACCEPT = [
    {"id": "two-holes", "says": "two holes through the base for M5 screws",
     "kind": "through_holes", "body": "Bracket", "count": 2},
    {"id": "length", "says": "60 mm long", "kind": "size", "axis": "x",
     "mm": 60, "tol_mm": 0.5},
    {"id": "walls", "says": "no wall thinner than 3 mm", "kind": "wall",
     "body": "Bracket", "min_mm": 3},
]

#: Seconds each request may take before the run is called stuck. The first
#: `build` starts the kernel, which takes longest on a cold machine.
LIMITS = {"initialize": 60, "tools/list": 60, "build": 240, "accept": 60,
          "check": 240, "render": 180}
CLOSE_LIMIT = 180


def default_project() -> Path:
    """A folder of its own in the support folder, so nothing is written where
    the person happens to be standing."""
    return paths.support_dir() / "try" / time.strftime("%Y%m%d-%H%M%S")


def server_command(workspace: Path) -> list[str]:
    """The command a client runs, with a workspace of its own. No `--run-dir`:
    a server started with one is a benchmark runner's and offers no `export`."""
    if INSTALLED:
        head = [sys.executable, "-m", "intuition_cad", "serve"]
    else:
        head = [sys.executable, str(ROOT / "athena_mcp.py"), "serve"]
    return head + ["--workspace", str(workspace)]


class StepFailed(Exception):
    pass


class _Client:
    """A minimal MCP client over the server's stdin and stdout: one JSON
    object a line, each reply read with a time limit."""

    def __init__(self, command: list[str], cwd: Path, log: Path):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        env["AI_CAD_UPDATE_CHECK"] = "0"   # no network call from a check of this machine
        env["AI_CAD_TELEMETRY"] = "0"
        self._log = open(log, "w", encoding="utf-8")
        self.proc = subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self._log,
                                     text=True, env=env)
        self._lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.n = 0

    def _read(self) -> None:
        for line in self.proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def request(self, method: str, params: dict | None = None,
                limit: float = 60) -> dict:
        self.n += 1
        ident = self.n
        try:
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident,
                                              "method": method,
                                              "params": params or {}}) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise StepFailed(f"the server is not running ({exc})") from exc
        deadline = time.monotonic() + limit
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise StepFailed(f"no answer in {limit:g} s")
            try:
                line = self._lines.get(timeout=left)
            except queue.Empty:
                continue
            if line is None:
                raise StepFailed("the server stopped before it answered")
            try:
                reply = json.loads(line)
            except ValueError:
                raise StepFailed(f"the server wrote something that is not JSON-RPC: "
                                 f"{line[:200]!r}") from None
            if reply.get("id") == ident:
                return reply
            # a notification (progress) or another id: not this answer

    def call(self, tool: str, limit: float, **arguments) -> tuple[bool, str, list]:
        """(is_error, the text, the content blocks)."""
        reply = self.request("tools/call", {"name": tool, "arguments": arguments}, limit)
        if "error" in reply:
            return True, str(reply["error"].get("message")), []
        result = reply.get("result") or {}
        content = result.get("content") or []
        text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
        return bool(result.get("isError")), text, content

    def close(self, limit: float = CLOSE_LIMIT) -> int | None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            return self.proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            return None
        finally:
            self._log.close()


def _kernel_ready(no_kernel: bool, say) -> bool:
    import kernel_client
    exe = kernel_client.find_kernel()
    if exe is not None:
        say(f"CAD kernel: {exe}")
        return True
    if no_kernel:
        say("There is no CAD kernel on this machine, and --no-kernel says not to "
            "download one. " + kernel_client.install_hint())
        return False
    say("There is no CAD kernel on this machine yet: downloading FreeCAD, "
        "Intuition CAD's kernel, first (once; a few hundred MB).")
    import kernel_fetch
    try:
        kernel_fetch.fetch()
    except kernel_fetch.FetchError as exc:
        say(f"The CAD kernel could not be installed: {exc}")
        return False
    if kernel_client.find_kernel() is None:
        say("The download finished but the kernel is still not found. "
            + kernel_client.install_hint())
        return False
    return True


def _first_lines(text: str, n: int = 6) -> str:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return "\n".join("    " + ln for ln in lines[:n]) + (
        "\n    ..." if len(lines) > n else "")


def run(project: str | Path | None = None, no_kernel: bool = False,
        out=None) -> int:
    """The whole check. Returns the exit code: 0 when every step did what it
    should, 1 otherwise (each failure said)."""
    out = out or sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out, flush=True)

    say("Intuition CAD first-run check: build a sample part through the real "
        "MCP server, as your client would.")
    if not _kernel_ready(no_kernel, say):
        return 1
    folder = Path(project).expanduser().resolve() if project else default_project()
    design = folder / "parts" / f"{SAMPLE_NAME}.py"
    if design.exists() and design.read_text(encoding="utf-8") != SAMPLE:
        say(f"{design} exists and is not the sample; it was left alone. "
            "Name another folder with --project.")
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    build_dir = folder / "build"
    workspace = build_dir / "try-workspace"
    shutil.rmtree(workspace, ignore_errors=True)
    build_dir.mkdir(exist_ok=True)
    say(f"Project folder: {folder}")

    steps: list[tuple[str, float, bool, str]] = []
    started = time.monotonic()
    client = _Client(server_command(workspace), folder,
                     build_dir / "try-server.log")
    picture = exported = None
    failed = False

    def step(label: str, fn):
        nonlocal failed
        t0 = time.monotonic()
        try:
            ok, note = fn()
        except StepFailed as exc:
            ok, note = False, str(exc)
        took = time.monotonic() - t0
        steps.append((label, took, ok, note))
        say(f"  {'ok  ' if ok else 'FAIL'}  {label} ({took:.1f} s)")
        if note:
            say(_first_lines(note))
        failed = failed or not ok
        return ok

    def initialize():
        reply = client.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "intuition-cad-try", "version": "1"}},
            LIMITS["initialize"])
        info = (reply.get("result") or {}).get("serverInfo") or {}
        return "result" in reply, f"server {info.get('name', '?')} {info.get('version', '')}".strip()

    def tools():
        reply = client.request("tools/list", None, LIMITS["tools/list"])
        names = {t["name"] for t in (reply.get("result") or {}).get("tools") or []}
        missing = {"build", "accept", "check", "render", "export"} - names
        return not missing, (f"{len(names)} tools offered" if not missing else
                             f"{len(names)} tools offered; missing: {', '.join(sorted(missing))}")

    def init():
        # As a coding harness does: it writes the design file with its own tools
        # (the server's `init` is not in the core set since 2026-12-14).
        design.parent.mkdir(parents=True, exist_ok=True)
        design.write_text(SAMPLE, encoding="utf-8")
        return True, f"wrote the sample design to {design.relative_to(folder)}"

    def build():
        bad, text, _ = client.call("build", LIMITS["build"], design=SAMPLE_NAME)
        return not bad and "Built " in text, text

    def accept():
        bad, text, _ = client.call("accept", LIMITS["accept"], design=SAMPLE_NAME,
                                   items=ACCEPT)
        return not bad, ""

    def check():
        bad, text, _ = client.call("check", LIMITS["check"], design=SAMPLE_NAME)
        # One line an item: "- PASS two-holes: <says> - <the number>".
        verdicts = {}
        for ln in text.splitlines():
            ln = ln.strip()
            for word in ("PASS", "FAIL", "NOT MEASURED", "GIVEN UP"):
                if ln.startswith(f"- {word} "):
                    ident = ln[len(word) + 3:].split(":", 1)[0].strip()
                    verdicts[ident] = (word, ln[2:])
        ours = [verdicts.get(item["id"]) for item in ACCEPT]
        ok = not bad and all(v is not None and v[0] == "PASS" for v in ours)
        lines = [v[1] for v in verdicts.values()]
        return ok, "\n".join(lines) if lines and not bad else text

    def render():
        nonlocal picture
        bad, text, content = client.call("render", LIMITS["render"], design=SAMPLE_NAME)
        pngs = sorted(build_dir.glob(f"*{SAMPLE_NAME}*.png"),
                      key=lambda p: p.stat().st_mtime)
        picture = pngs[-1] if pngs else None
        has_image = any(b.get("type") == "image" for b in content)
        return (not bad and (has_image or picture is not None)), (
            text if bad else (f"picture: {picture}" if picture else "a picture was returned"))

    def export():
        nonlocal exported
        bad, text, _ = client.call("export", LIMITS["render"], design=SAMPLE_NAME,
                                   format="step")
        # "STEP: build/export/parts-bracket.step (12,345 bytes)"
        for ln in text.splitlines():
            if ln.startswith("STEP: ") and "(" in ln:
                path = folder / ln[6:].rsplit(" (", 1)[0].strip()
                if path.is_file() and path.read_bytes()[:12] == b"ISO-10303-21":
                    exported = path
        return not bad and exported is not None, text

    if step("start the server and say hello (initialize)", initialize):
        step("list its tools", tools)
        if step("write the sample design, as your client would", init) \
                and step("build parts/bracket.py", build):
            step("declare what it must be (accept: 2 holes, 60 mm long, walls >= 3 mm)",
                 accept)
            step("measure it (check)", check)
            step("draw it (render)", render)
            step("write it as a STEP file (export)", export)
    t0 = time.monotonic()
    code = client.close()
    stopped = code is not None
    took = time.monotonic() - t0
    steps.append(("end the run and stop the server", took, stopped, ""))
    say(f"  {'ok  ' if stopped else 'FAIL'}  end the run and stop the server ({took:.1f} s)"
        + ("" if stopped else f"\n    it did not stop within {CLOSE_LIMIT} s and was killed"))
    failed = failed or not stopped
    total = time.monotonic() - started

    say("")
    if failed:
        say(f"Something did not work ({total:.0f} s in all). The server's own log: "
            f"{build_dir / 'try-server.log'}")
        say("`doctor` says what this machine lacks: "
            + ("intuition-cad doctor" if INSTALLED else "python3 athena_mcp.py doctor"))
        return 1
    say(f"Done in {total:.0f} s. The server built, measured and drew the sample "
        "bracket and wrote it as a STEP file:")
    say(f"  the design      {design}")
    if picture:
        say(f"  its picture     {picture}")
    say(f"  the STEP file   {exported}  ({exported.stat().st_size // 1024} KB; opens in Fusion, FreeCAD, SolidWorks, a slicer)")
    say(f"  the check       {build_dir / 'check.md'}" if (build_dir / "check.md").exists()
        else f"  build records   {build_dir}")
    say("")
    say("Your MCP client does the same when you ask it in words. Open it in a "
        f"project folder and try: \"use {NAME}: write parts/bracket.py, "
        "an angle bracket with two M5 holes, and build it\".")
    return 0
