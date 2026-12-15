"""Times held, wall_thickness, check and part_pairs-through-`integrate`-free queries on an example,
cold and after editing one number of `P`, through the real server.

    python3 tools/bench_incremental.py [example ...] [--edit key=value]

Prints one line per step: seconds and a short digest of the answer, so a run
before and after a change can be compared for time AND for identical answers.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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
                                 "clientInfo": {"name": "bench", "version": "0"}})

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
        r = reply["result"]
        return r["isError"], "\n".join(b.get("text", "") for b in r["content"] if b.get("type") == "text")

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def digest(text):
    text = re.sub(r"\d+(\.\d+)? ?s\b", "<t>", text)       # timings differ, nothing else may
    text = re.sub(r"\"kept\": ?\{[^}]*\}|kept: \{[^}]*\}", "", text)
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def main(argv):
    edit = None
    if "--edit" in argv:
        i = argv.index("--edit")
        edit = argv[i + 1]
        del argv[i:i + 2]
    tmp = Path(tempfile.mkdtemp(prefix="athena-bench-inc-"))
    # --workspace DIR keeps the workspace (and its result cache) between runs
    keep = None
    if "--workspace" in argv:
        i = argv.index("--workspace")
        keep = Path(argv[i + 1])
        del argv[i:i + 2]
    names = argv or ["desk-robot-arm", "gearbox", "hinged-box", "pi-zero-case", "wall-bracket"]
    for name in names:
        project = tmp / name
        shutil.copytree(ROOT / "examples" / name, project, ignore=shutil.ignore_patterns("build", "*.png"))
        designs = sorted(str(p.relative_to(project)) for p in project.glob("parts/*.py")) \
            + sorted(str(p.relative_to(project)) for p in project.glob("assemblies/*.py"))
        design = designs[-1] if name == "wall-bracket" else designs[0]
        c = Client(project, (keep or tmp) / f"ws-{name}")
        def step(label, tool, **a):
            t = time.monotonic()
            bad, text = c.call(tool, **a)
            print(f"{name:15} {label:28} {time.monotonic() - t:7.2f}s  {'ERR ' if bad else ''}{digest(text)}", flush=True)
            return text
        try:
            for d in designs:
                step("build " + d.split("/")[-1], "build", design=d)
            for rnd in ("cold", "again"):
                step(f"held {rnd}", "measure", query="held", args={}, design=design)
                step(f"walls {rnd}", "measure", query="wall_thickness", args={}, design=design)
                step(f"check {rnd}", "check", design=design)
            if edit:
                key, val = edit.split("=")
                f = project / design
                src = f.read_text()
                new = re.sub(rf'("{key}"\s*:\s*)[-\d.]+', rf"\g<1>{val}", src, count=1)
                assert new != src, "edit did not change the file"
                f.write_text(new)
                step("build edited", "build", design=design)
                step("held edited", "measure", query="held", args={}, design=design)
                step("walls edited", "measure", query="wall_thickness", args={}, design=design)
                step("check edited", "check", design=design)
        finally:
            c.close()


main(sys.argv[1:])
