"""The example projects in `examples/`, each built and checked through the REAL
server and kernel, as a person's Claude Code would drive them.

For every example a copy of its folder is the project the server is started in
(the example itself is never written to): every design in `parts/` and
`assemblies/` is built with `build`, then `check scope=project` measures every
`[[requirement]]` in its `project.toml`. Each requirement must PASS, or read NOT
MEASURED with the reason in its row; none may FAIL, and the table must hold every
requirement the file states (a requirement that silently dropped out would pass
by not being there).

    ATHENA_EXAMPLES_PICTURES=1 python3 tests/test_kernel_examples.py

also renders each example's chosen view and writes it, at most 640 px wide, to
`examples/<name>/picture.png`, the picture its README and the listings show.

SKIPS when no kernel is installed. `test_examples` checks the files without one.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

EXAMPLES = ROOT / "examples"
PICTURES = os.environ.get("ATHENA_EXAMPLES_PICTURES") == "1"
TMP = Path(tempfile.mkdtemp(prefix="athena-examples-"))

#: example -> the design its picture shows and the render arguments.
PICTURE = {
    "wall-bracket": ("assemblies/shelf.py", {"view": "iso_below"}),
    "gearbox": ("parts/gearbox.py", {"view": "iso"}),
    "hinged-box": ("parts/box.py", {"view": "iso", "pose": {"lid hinge": 75}}),
    "desk-robot-arm": ("parts/arm.py", {"view": "iso", "pose": {"yaw": 30, "shoulder": 30, "elbow": -45}}),
    "pi-zero-case": ("parts/case.py", {"view": "iso", "section": {"axis": "y", "at": 18.5, "keep": "+"}}),
    "rc-car": ("parts/car.py", {"view": "iso", "pose": {"steerL": 20}}),
    "dock-robot": ("assemblies/charging.py", {"view": "iso"}),
}


class Client:
    def __init__(self, project, workspace):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve", "--workspace", str(workspace)],
            cwd=str(project), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return result["isError"], "\n".join(b.get("text", "") for b in result["content"]
                                            if b.get("type") == "text")

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def rows(table: str) -> list[dict]:
    """build/check.md's results as {status, design, from, id, says, measured}."""
    out = []
    for line in table.splitlines():
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        if len(cells) == 6 and cells[0] in ("PASS", "FAIL", "NOT MEASURED", "GIVEN UP"):
            out.append(dict(zip(("status", "design", "from", "id", "says", "measured"), cells)))
    return out


def shrink(src: Path, dst: Path) -> None:
    """The render at most 640 px wide (Pillow), else as drawn."""
    try:
        from PIL import Image
    except ImportError:
        shutil.copy(src, dst)
        return
    with Image.open(src) as im:
        im = im.convert("RGB")
        if im.width > 640:
            im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
        im.save(dst, optimize=True)


names = sorted(p.name for p in EXAMPLES.iterdir() if (p / "project.toml").is_file())
check("there are seven example projects, each with a picture chosen",
      len(names) == 7 and set(names) == set(PICTURE), names)

for name in names:
    section(name)
    src = EXAMPLES / name
    project = TMP / name
    shutil.copytree(src, project, ignore=shutil.ignore_patterns("build", "*.png"))
    stated = tomllib.loads((src / "project.toml").read_text())["requirement"]
    designs = sorted(p.relative_to(project).as_posix() for p in project.glob("parts/*.py")) \
        + sorted(p.relative_to(project).as_posix() for p in project.glob("assemblies/*.py"))
    started = time.monotonic()
    c = Client(project, TMP / f"ws-{name}")
    try:
        for design in designs:
            bad, text = c.call("build", design=design)
            check(f"{design} builds", not bad and text.startswith(f"Built {design}"), text[:600])
        bad, text = c.call("check", scope="project")
        check("`check scope=project` answers, and builds nothing more", not bad
              and "Built first" not in text, text[:600])
        table = (project / "build" / "check.md").read_text()
        got = rows(table)
        print("      " + "\n      ".join(f"{r['status']:13} {r['id']}: {r['measured'][:150]}"
                                         for r in got))
        check(f"every one of the {len(stated)} requirements is in the table",
              sorted(r["id"] for r in got if r["from"] == "requirement")
              == sorted(r["id"] for r in stated), [r["id"] for r in got])
        check("none FAILS", not [r for r in got if r["status"] == "FAIL"],
              [(r["id"], r["measured"]) for r in got if r["status"] == "FAIL"])
        check("each passes, or is NOT MEASURED with its reason in its row",
              all(r["status"] == "PASS" or (r["status"] == "NOT MEASURED" and len(r["measured"]) > 20)
                  for r in got), [(r["id"], r["status"]) for r in got])
        design, args = PICTURE[name]
        bad, text = c.call("render", design=design, **args)
        check(f"a picture of {design} is drawn", not bad, text[:300])
        drawn = sorted((project / "build").glob("*.png"))
        check("  ...and kept under build/", len(drawn) >= 1, drawn)
        if PICTURES and drawn:
            shrink(drawn[0], src / "picture.png")
            print(f"      wrote {src / 'picture.png'}")
        check("the committed picture is there", (src / "picture.png").is_file())
    finally:
        c.close()
    print(f"      {name}: {time.monotonic() - started:.0f} s")

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=40))
