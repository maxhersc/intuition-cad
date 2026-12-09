"""`review` through the REAL server and kernel (DESIGN_REVIEW.md).

One small machine is built from a file in a temp project: a grounded base, an arm on a
revolute joint with limits, and a bought block sealed inside the base. Then:

  * `review` writes `build/review/<design>/packet.md` and PNG pictures, and answers
    with the text and one image block per picture, at the sizes it asked for;
  * the packet carries the request as given, `ATHENA.md`, the design's `project.toml`
    requirement and an `accept` item measured again, the joint with its axis and
    limits as the kernel holds them, the sealed block as `held` finds it, the sweep,
    balance and statics of the machine, and pictures of sections and of poses;
  * it carries nothing of how the design was made: not the program, a comment in it or
    a parameter's name;
  * it reads: the design file, the kernel's state and what the next `check` says are
    what they were;
  * an unbuilt design file and an empty design are said in words.

SKIPS when no kernel is installed.
"""
import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-review-"))
PROJECT = TMP / "lift"
(PROJECT / "parts").mkdir(parents=True)

PROGRAM = '''# SECRETREASON: the arm is thin because it was quicker to draw
P = {"secretwidth": 60}
base = Part.makeBox(P["secretwidth"], 40, 20)
base = base.cut(Part.makeBox(14, 14, 14, V(8, 8, 3)))
add_body("base", base)
add_body("cell", Part.makeBox(14, 14, 14, V(8, 8, 3)), kind="bought",
         mass_g=9, mass_source="datasheet: maker p.1")
add_body("arm", Part.makeBox(80, 8, 4, V(30, 16, 22)))
add_body("pin", Part.makeCylinder(3, 6, V(40, 20, 20)))
make_part("Base", ["base"], grounded=True)
make_part("Cell", ["cell"])
make_part("Arm", ["arm", "pin"])
joint("cell_seat", moving="Cell", fixed="Base", kind="rigid", origin=V(15, 15, 10), axis="z")
joint("lift", moving="Arm", fixed="Base", kind="revolute", origin=V(40, 20, 20), axis="z",
      range=(-30, 45))
'''
(PROJECT / "parts" / "lift.py").write_text(PROGRAM, encoding="utf-8")
(PROJECT / "ATHENA.md").write_text("- printer: a 0.4 mm nozzle\n", encoding="utf-8")
(PROJECT / "project.toml").write_text(
    '[[requirement]]\nid = "thick"\ndesign = "lift"\nkind = "wall"\nbody = "arm"\nmin_mm = 6\n'
    'says = "the arm is nowhere under 6 mm thick"\n',
    encoding="utf-8")


class Client:
    def __init__(self, workspace, **extra_env):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF", "AI_CAD_REVIEWER")}
        env.update(extra_env)
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / workspace)], cwd=str(PROJECT),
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

    def blocks(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, [{"type": "text", "text": reply["error"]["message"]}]
        return reply["result"]["isError"], reply["result"]["content"]

    def call(self, tool, **arguments):
        bad, blocks = self.blocks(tool, **arguments)
        return bad, "\n".join(b.get("text", "") for b in blocks)

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def png_size(data: bytes):
    return struct.unpack(">II", data[16:24]) if data[:8] == b"\x89PNG\r\n\x1a\n" else None


c = Client("ws-a")
try:
    section("What there is nothing to review in")
    bad, text = c.call("review", design="parts/lift.py")
    check("a design file this server has not built is said, with what to do",
          bad and "has not been built" in text and "`build`" in text, text[:200])
    bad, text = c.call("review")
    check("a scratch design with no body is said", bad and "no body" in text, text[:200])

    section("The packet of a built design")
    bad, text = c.call("build", design="parts/lift.py")
    check("the machine builds", not bad and "Built parts/lift.py" in text, text[:400])
    bad, text = c.call("accept", design="parts/lift.py",
                       items=[{"id": "reach_it", "kind": "size", "body": "arm", "axis": "x",
                               "min_mm": 100, "says": "the arm is at least 100 mm long"}])
    check("an acceptance item is declared", not bad, text[:300])
    before_state = c.call("state", design="parts/lift.py")[1]
    before_check = c.call("check", design="parts/lift.py")[1]

    bad, blocks = c.blocks("review", design="parts/lift.py",
                           brief="A lifting arm on a base that holds a cell.")
    text = "\n".join(b.get("text", "") for b in blocks)
    images = [base64.b64decode(b["data"]) for b in blocks if b["type"] == "image"]
    folders = sorted((PROJECT / "build" / "review").glob("*"))
    folder = folders[0] if folders else PROJECT / "missing"
    pngs = sorted(folder.glob("*.png"))
    written = (folder / "packet.md").read_text(encoding="utf-8") if (folder / "packet.md").is_file() else ""
    check("review answers, writes packet.md and the pictures under build/review/<design>/",
          not bad and len(folders) == 1 and written and pngs, (bad, folders, text[:600]))
    check("one image block per picture written, each the PNG on disk",
          len(images) == len(pngs) and sorted(images) == sorted(p.read_bytes() for p in pngs),
          (len(images), len(pngs)))
    sizes = {png_size(i) for i in images}
    check("the pictures are the sizes the packet asks for (named, others, poses)",
          sizes == {(960, 720), (800, 600), (640, 480)}, sizes)
    check("the request as given and ATHENA.md are in it",
          "A lifting arm on a base that holds a cell." in written and "0.4 mm nozzle" in written,
          written[:900])
    lines = written.splitlines()
    check("the project.toml requirement is measured and fails with the arm's 4 mm",
          any("FAIL thick" in ln and "4.0" in ln for ln in lines),
          [ln for ln in lines if "thick" in ln][:6])
    check("the acceptance item is measured again: the 80 mm arm fails a 100 mm minimum",
          any("FAIL reach_it" in ln and "80" in ln for ln in lines),
          [ln for ln in lines if "reach_it" in ln][:6])
    check("the joint is as the kernel records it: parts, axis, origin and limits",
          "lift" in written and "-30" in written and "45" in written and "(40, 20, 20)" in written,
          [ln for ln in written.splitlines() if "lift" in ln][:12])
    check("`held` finds the sealed cell, measured",
          "base, cell cannot be taken apart" in written,
          [ln for ln in written.splitlines() if "cell" in ln][:12])
    check("a machine gets its sweep, balance and statics",
          all(w in written for w in ("no collision over", "centre of mass", "lift (revolute) holds")),
          written[-3000:])
    names = " | ".join(p.name for p in pngs)
    captions = "\n".join(b["text"] for b in blocks if b["type"] == "text" and ".png:" in b["text"])
    check("there are sections and a pose among the pictures",
          "the whole design cut at x" in captions and "through the middle of the bought body cell" in captions
          and "posed with lift at its limit 45 deg" in captions,
          captions)
    check("it holds nothing of how the design was made: no program, comment or parameter name",
          not any(w in text for w in ("SECRETREASON", "secretwidth", "makeBox", "add_body("))
          and "quicker to draw" not in text,
          [w for w in ("SECRETREASON", "secretwidth", "makeBox", "add_body(") if w in text])

    section("It reads")
    check("the design file is as it was",
          (PROJECT / "parts" / "lift.py").read_text(encoding="utf-8") == PROGRAM)
    after_state = c.call("state", design="parts/lift.py")[1]
    check("the state is as it was (the poses were computed, never applied)",
          after_state == before_state, (before_state[:400], after_state[:400]))
    after_check = c.call("check", design="parts/lift.py")[1]
    check("`check` says what it said before: the packet gates and changes nothing",
          after_check.count("FAIL") == before_check.count("FAIL"), after_check[:600])

    section("Without pictures, and again")
    bad, blocks = c.blocks("review", design="parts/lift.py", pictures=False)
    text = "\n".join(b.get("text", "") for b in blocks)
    check("`pictures: false` answers with text only, naming the folder, and says no request was given",
          not bad and [b["type"] for b in blocks] == ["text"] and "build/review/" in text
          and "NOT GIVEN" in text, ([b["type"] for b in blocks], text[:900]))
    check("a second review leaves the same set of files",
          [p.name for p in sorted(folder.glob("*.png"))] == [p.name for p in pngs],
          ([p.name for p in sorted(folder.glob("*.png"))], names))
finally:
    c.close()

raise SystemExit(report(min_checks=18))
