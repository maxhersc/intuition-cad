"""Designs as files, through the REAL MCP server and kernel (ENGINEERING_MCP.md 4-5).

A client here does what Claude Code does: the server is started IN the person's
project folder, the design is written with an ordinary file write (not through
any tool), `build` reads the file, the file is edited on disk and built again,
and `project` says which files are fresh or stale.

  * `init` lays the project out and touches nothing that is there;
  * `build {design}` makes what the FILE says, answers what it made and what
    changed since the file's last build, and fails without touching the file;
  * the part is kept by the file's hash: a second build of an unchanged file is
    free, and a kernel that no longer holds it is rebuilt (in process, below);
  * `program` / `program_edit` / `undo` WRITE the file; `program_edit` edits what
    the file says NOW (including a hand edit); `recipe` returns the file;
  * `project` lists parts, fresh or STALE, bodies, volume and the last check's
    failures, from the folder and `build/` (so it is the same in any server);
  * renders and a too-big answer go under `build/`; `session` still works.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-project-files-"))
PROJECT = TMP / "robot"
PROJECT.mkdir()

BASE = '''P = {"w": 40, "d": 30, "h": 10}   # the base plate
base = Part.makeBox(P["w"], P["d"], P["h"])
add_body("Base", base)
'''


class Client:
    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / "ws")], cwd=str(PROJECT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
        return result["isError"], "\n".join(b.get("text", "") for b in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


c = Client()
try:
    section("the surface: project tools in, the run ceremony and Claude Code's own tools out")
    names = {t["name"] for t in c.send("tools/list")["result"]["tools"]}
    check("project and build are offered; init and program are not (a coding harness writes files itself)",
          {"project", "build"} <= names and not {"init", "program", "program_edit"} & names, sorted(names))
    check("begin, git, doc and note are not", not ({"begin", "git", "doc", "note"} & names), names)

    section("init lays the project out")
    bad, text = c.call("init", name="Robot arm")
    check("init made parts, assemblies and build", not bad and "parts/" in text
          and "assemblies/" in text and "build/" in text, text)
    check("  ...on disk, with build/ ignored", (PROJECT / "parts").is_dir()
          and (PROJECT / "assemblies").is_dir() and "build/" in (PROJECT / ".gitignore").read_text())
    bad, text = c.call("init")
    check("a second init makes nothing", not bad and "Made nothing" in text, text)
    bad, text = c.call("project")
    check("project of an empty layout says so", not bad and "Designs: none yet" in text
          and "Robot arm" in text and "no ATHENA.md" in text, text)

    section("a design is a file the client writes itself, then builds")
    (PROJECT / "parts" / "base.py").write_text(BASE)
    bad, text = c.call("project")
    check("the file the client wrote is listed as never built",
          "parts/base.py: never built" in text, text)
    bad, text = c.call("state", design="base")
    check("state on a design that was never built says to build it",
          "has not been built in this server yet" in text, text[:200])
    bad, text = c.call("build", design="base")
    check("build makes what the file says: a 40 x 30 x 10 base",
          not bad and "Built parts/base.py" in text and "Base  40 x 30 x 10 mm" in text
          and "First build of this file" in text, text)
    check("  ...and the file is exactly as the client wrote it", (PROJECT / "parts" / "base.py").read_text() == BASE)
    bad, text = c.call("project")
    check("project now says fresh, with its body and volume",
          "parts/base.py: fresh" in text and "1 body, 12 cm3" in text and "[held in this server]" in text, text)
    record = json.loads((PROJECT / "build" / "parts__base.build.json").read_text())
    check("the build left its record under build/", record["file"] == "parts/base.py"
          and len(record["sha256"]) == 64 and record["bodies"][0]["name"] == "Base")
    bad, text = c.call("state", design="parts/base.py")
    check("state by path is the same design", "Base" in text and "changed on disk" not in text
          and "has not been built" not in text, text[:200])

    section("an unchanged file is not rebuilt")
    started = time.monotonic()
    bad, text = c.call("build", design="base")
    check("a second build of the same text is free and says so",
          not bad and "unchanged since its last build" in text and "nothing was rebuilt" in text, text)
    check("  ...and gives the same part", "Base  40 x 30 x 10 mm" in text)
    check("  ...and the recorded time did not move", json.loads(
        (PROJECT / "build" / "parts__base.build.json").read_text())["built_at"] == record["built_at"])

    section("the client edits the file; the part follows only when it builds")
    (PROJECT / "parts" / "base.py").write_text(BASE.replace('"w": 40', '"w": 55'))
    bad, text = c.call("project")
    check("project says the file is STALE", "parts/base.py: STALE" in text, text)
    bad, text = c.call("state", design="base")
    check("state says the file changed since it was built, and shows the OLD part",
          "changed on disk since its last build" in text and "40.0" in text, text[:300])
    bad, text = c.call("build", design="base")
    check("build makes the new part and says what changed",
          not bad and "Base  55 x 30 x 10 mm" in text and "~ Base" in text
          and "40 x 30 x 10 mm -> 55 x 30 x 10 mm" in text and "volume 12 -> 16.5 cm3" in text, text)
    bad, text = c.call("project")
    check("project is fresh again", "parts/base.py: fresh" in text and "16.5 cm3" in text, text)

    section("a build that fails changes nothing, and the file is still the client's")
    broken = BASE.replace("makeBox(", "makeBoxx(")
    (PROJECT / "parts" / "base.py").write_text(broken)
    bad, text = c.call("build", design="base")
    check("a program that raises is an error that names the file and says the design is as it was",
          bad and "FAILED, and the design is as it was" in text and "parts/base.py was not changed" in text, text[:300])
    check("  ...and the client's file is untouched", (PROJECT / "parts" / "base.py").read_text() == broken)
    bad, text = c.call("state", design="base")
    check("  ...and the part is still the last good one (55 mm)", "55.0" in text, text[:300])
    (PROJECT / "parts" / "base.py").write_text(BASE.replace('"w": 40', '"w": 55'))
    bad, text = c.call("build", design="base")
    check("restoring the text that was last built is a free build (the kernel part is the same)",
          not bad and "unchanged since its last build" in text, text[:200])

    section("program, program_edit and recipe go through the FILE")
    bad, text = c.call("program", design="parts/lid.py", code=(
        'P = {"t": 4}\nadd_body("Lid", Part.makeBox(40, 30, P["t"]))\n'), why="the lid")
    lid_file = PROJECT / "parts" / "lid.py"
    check("program with a design that is a file creates the file once it builds",
          not bad and lid_file.exists() and 'add_body("Lid"' in lid_file.read_text()
          and "Wrote parts/lid.py" in text, text[:300])
    lid_file.write_text("# hand-written note\n" + lid_file.read_text())
    bad, text = c.call("program_edit", design="lid", edits=[{"old": '"t": 4', "new": '"t": 6'}])
    check("program_edit edits what the file says NOW, so a hand edit survives",
          not bad and lid_file.read_text().startswith("# hand-written note\n")
          and '"t": 6' in lid_file.read_text(), lid_file.read_text()[:120] + " / " + text[:200])
    bad, text = c.call("state", design="lid")
    check("  ...and the part is the edited one (6 mm)", "40.0×30.0×6.0" in text.replace("x", "×"), text[:300])
    bad, text = c.call("recipe", design="lid")
    check("recipe returns the file's own text", not bad and "# hand-written note" in text
          and "parts/lid.py" in text, text[:200])
    bad, text = c.call("undo", design="lid")
    check("undo puts the previous program back, and writes the file back",
          not bad and '"t": 4' in lid_file.read_text(), text[:200])
    bad, text = c.call("project")
    check("project lists both files", "parts/base.py: fresh" in text and "parts/lid.py: fresh" in text, text)

    section("the last check's failures, a picture and a big answer land under build/")
    c.call("accept", design="base", items=[{"id": "size", "says": "30 mm long", "kind": "size",
                                             "axis": "longest", "mm": 30, "tol_mm": 0.5}])
    bad, text = c.call("check", design="base")
    check("check measures the design", not bad and "FAIL" in text.upper(), text[:300])
    bad, text = c.call("project")
    check("project names the failing item", "last check failed: size" in text, text)
    bad, text = c.call("done", design="base", summary="the base")
    check("done reports and ends (it does not refuse)", not bad and "Run ended." in text, text[:200])
    bad, text = c.call("render", design="base")
    check("render wrote the picture into the project's build/",
          not bad and (PROJECT / "build" / "parts__base-iso.png").stat().st_size > 1000, text)
    many = "for i in range(150):\n    add_body(f'B{i}', Part.makeBox(5, 5, 5, V(i * 7, 0, 0)))\n"
    (PROJECT / "parts" / "many.py").write_text(many)
    c.call("build", design="many")
    bad, text = c.call("state", design="many")
    big = PROJECT / "build" / "state-parts__many.txt"
    check("a state too big for a reply is written whole under build/ and the reply names it",
          not bad and "build/state-parts__many.txt" in text and len(text) < 5000
          and big.exists() and "B149" in big.read_text(), text[-300:])

    section("a design must be inside the project; session still works")
    bad, text = c.call("build", design="../outside.py")
    check("a path out of the project is refused", bad and "outside the project" in text, text)
    bad, text = c.call("build")
    check("build with no design says what to pass", bad and "needs a design" in text, text)
    bad, text = c.call("build", design="nothere")
    check("a design file that does not exist says how to make it",
          bad and "does not exist" in text and "program" in text, text)
    bad, text = c.call("program", session="old", code=BASE, why="the old way")
    check("the deprecated `session` is still a scratch design with no file",
          not bad and "Wrote" not in text and not (PROJECT / "parts" / "old.py").exists(), text[:200])
    bad, text = c.call("project")
    check("project lists the scratch design apart from the files", "Scratch designs in this server" in text
          and "old: 1 body" in text, text[-300:])
finally:
    c.close()

section("a kernel that no longer holds the part rebuilds it (in process)")
import workspace  # noqa: E402
workspace.apply(TMP / "ws-inproc")
os.chdir(PROJECT)
import athena_mcp  # noqa: E402
import llm  # noqa: E402

server = athena_mcp.AthenaServer(session_id="inproc")


def rpc(tool, **arguments):
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments}})
    result = reply["result"]
    return result["isError"], "\n".join(b.get("text", "") for b in result["content"])


try:
    bad, text = rpc("build", design="base")
    check("first build in this process", not bad and "Built parts/base.py" in text, text[:200])
    bad, text = rpc("build", design="base")
    check("the second is free", "unchanged since its last build" in text, text[:200])
    slot = server.slots["file:parts/base.py"]
    with server._aim(slot):
        llm.send_request_to_fusion("new_document")          # the kernel loses the part
    bad, text = rpc("build", design="base")
    check("the file is the same but the kernel lost its part: it is REBUILT",
          not bad and "Built parts/base.py" in text and "unchanged" not in text, text[:200])
    check("  ...and says what the part is again", "Base  55 x 30 x 10 mm" in text, text[:300])
    # FULL_ANSWERS.md §2: what the kernel says of a program (an unseeded random
    # draw) and what the program printed are in `build`'s answer, which had neither
    (PROJECT / "parts" / "noisy.py").write_text(
        "import random\nimport numpy as np\nP = {'w': 20}\n"
        "w = P['w'] + random.random() * 0.001\nprint('width chosen', round(float(np.round(w)), 1))\n"
        "add_body('Plate', Part.makeBox(w, 10, 2))\n")
    bad, text = rpc("build", design="noisy")
    check("a program may import numpy and random, and `build` says an unseeded draw "
          "and shows what the program printed",
          not bad and "no seed" in text and "The program printed:\nwidth chosen 20.0" in text, text)
finally:
    server.close()

import shutil  # noqa: E402
os.chdir(ROOT)
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=45))
