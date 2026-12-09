"""Intuition CAD's MCP server, driven over stdio against the REAL kernel (MAX-46).

A client here is this script speaking JSON-RPC to `python athena_mcp.py`, as
Claude Code or any MCP client would. No model is involved at all: the claim is
that the harness's guards hold for a client that is not Intuition CAD's own loop —
`done` is refused on a measured miss and accepted once the part meets the
list, a guarded script that misses its declaration is rolled back, `rewind`
replays the recipe, and the run is recorded (ledger row) as any run is.

SKIPS when no kernel is installed, which is a result and not a failure.
"""
import json
import subprocess
import sys

from _harness import ROOT, check, report, section

import os as _os  # noqa: E402
# These drive the TYPED tools over MCP; the `program` default (2026-11-27)
# is tested in test_program_recipe.py and test_kernel_program.py.
_os.environ["AI_CAD_AUTHORING"] = "actions"

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

import ledger  # noqa: E402
import llm  # noqa: E402


class Client:
    """One server process and the MCP calls to it."""

    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py")], cwd=str(ROOT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True)
        self.lines, self.n = [], 0
        self.send("initialize", {"protocolVersion": "2025-06-18",
                                 "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n,
                                          "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        self.lines.append(line)
        return json.loads(line)

    def call(self, name, **arguments):
        reply = self.send("tools/call", {"name": name, "arguments": arguments})
        result = reply["result"]
        text = "\n".join(c.get("text", "") for c in result["content"])
        return result["isError"], text, result

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def box(name, l, w, h, x=0, y=0, z=0):
    return dict(body_name=name, length_mm=l, width_mm=w, height_mm=h,
                center_x_mm=x, center_y_mm=y, base_z_mm=z, why=f"the {name}")


HOLES = {"id": "holes", "says": "four mounting holes", "kind": "through_holes",
         "body": "Plate", "count": 4}
SIZE = {"id": "size", "says": "60 mm long", "kind": "size", "axis": "longest",
        "mm": 60, "tol_mm": 0.5}

c = Client()
try:
    section("A client sees Intuition CAD's tools")
    tools = c.send("tools/list")["result"]["tools"]
    names = {t["name"] for t in tools}
    check("the catalog's actions and the harness's tools are listed",
          {"extrude_rectangle", "hole", "fillet_edges", "accept", "check",
           "script", "rewind", "done", "build", "project", "render"} <= names, sorted(names)[:10])
    check("begin, git, doc and note are not (the run ceremony and Claude Code's own tools)",
          not ({"begin", "git", "doc", "note"} & names))
    check("ask_user is not", "ask_user" not in names)
    bad, text, _ = c.call("state")
    check("the first call opens a run on an empty part", not bad and "bodies: none" in text.lower(), text)

    section("done REPORTS the acceptance list to a client, which decides (owner, 2026-11-29)")
    bad, text, _ = c.call("accept", items=[HOLES, SIZE])
    check("accept takes the list", not bad and "2 item(s)" in text, text)
    bad, text, _ = c.call("extrude_rectangle", **box("Plate", 60, 40, 8))
    check("an action builds, and reports the list against the part",
          not bad and "Plate" in text and "Acceptance:" in text, text)
    c.call("fillet_edges", body_name="Plate", radius_mm=1.0)
    runs_before = len(ledger.read(llm.LOG_DIR))
    bad, text, _ = c.call("done", summary="A 60 x 40 plate with four holes.")
    check("done on a plate with no holes is NOT refused: it reports the measured number",
          not bad and "Run ended." in text and "REFUSED" not in text
          and "0 through-hole" in text and "1 measured item(s) fail: holes" in text, text)
    rows_now = ledger.read(llm.LOG_DIR)
    check("  ...and the run ended, recorded as not done (an item was not met)",
          len(rows_now) == runs_before + 1 and rows_now[-1].ended.startswith("not done")
          and "not met" in rows_now[-1].ended, [r.ended for r in rows_now[-2:]])
    bad, text, _ = c.call("hole", body_name="Plate", center_x_mm=-20, center_y_mm=-10,
                          dia_mm=4, more_centers_mm="20,-10,-20,10,20,10")
    check("the holes are cut", not bad, text)

    section("a guarded script: kept when it holds, rolled back when it misses")
    notch = "set_body('Plate', body('Plate').cut(Part.makeBox(5, 5, 5, V(-30, -20, 3))))"
    bad, text, _ = c.call("script", code=notch, why="notch one corner",
                          expect={"volume": "decrease", "bodies": 1})
    check("a notch that holds its declaration is kept", not bad
          and "postcondition held" in text, text)
    bad, text, _ = c.call("script", code="set_body('Plate', body('Plate'))",
                          expect={"volume": "decrease"}, why="hollow it")
    check("a script that changes nothing, declared a decrease, is ROLLED BACK",
          bad and "ROLLED BACK" in text and "declared a decrease" in text, text)
    bad, text, _ = c.call("script", code="pass", why="no declaration")
    check("a script with no declaration is refused before it runs",
          bad and "`expect` is required" in text, text)

    section("rewind replays the recipe, script included")
    bad, text, _ = c.call("rewind", changes=[
        {"change": "number", "entry": 1, "slot": "length_mm", "to": 70}])
    check("a resize replays the box, the fillet, the holes and the script",
          not bad and "Changed the part" in text, text)
    bad, text, _ = c.call("state")
    check("state shows the 70 mm plate", "70.0" in text, text)

    section("done is accepted once the part meets the list, and the run is recorded")
    bad, text, _ = c.call("accept", items=[{**SIZE, "says": "70 mm long", "mm": 70}])
    check("the size item is revised to the new length",
          not bad and "revised" in text.lower(), text)
    bad, text, _ = c.call("done", summary="A 70 x 40 plate with four holes.")
    check("done is accepted and reports each item as measured",
          not bad and "Run ended." in text and "PASS holes" in text
          and "4 through-holes" in text, text)
    rows = ledger.read(llm.LOG_DIR)
    check("the ledger has a condition B row that completed",
          bool(rows) and ledger.condition_of(rows[-1].config) == "B" and rows[-1].ended == "completed",
          str(rows[-1:]))
    image = c.call("render")[2]["content"][0]
    check("render returns a PNG", image.get("type") == "image"
          and image.get("mimeType") == "image/png",
          {k: v for k, v in image.items() if k != "data"})
    bad, _, msg = c.call("render", section={"axis": "z", "at": 3})
    content = msg["content"]
    check("render with a section: a sentence saying where it cut, then the iso and the "
          "flat view onto the cut",
          not bad and content[0]["type"] == "text" and "section at z = 3 mm" in content[0]["text"]
          and [x["type"] for x in content[1:]] == ["image", "image"]
          and "iso, top" in content[0]["text"], content[0])
    bad, text, _ = c.call("render", view="back", bodies=["Gear"])
    check("render naming a body that is not there is refused with the bodies there are",
          bad and "no picture" in text and "Plate" in text, text)

    section("a client that leaves after building without done ends NOT DONE")
    c.call("state")
    c.call("accept", items=[{"id": "size", "says": "30 mm", "kind": "size",
                             "axis": "z", "mm": 30}])
    c.call("extrude_rectangle", **box("Cube", 30, 30, 30))
    check("every line the server wrote to stdout was a protocol message",
          all(json.loads(line).get("jsonrpc") == "2.0" for line in c.lines))
finally:
    c.close()

check("closing stdin stops the server", c.proc.returncode is not None)
rows = ledger.read(llm.LOG_DIR)
check("the abandoned run is on the ledger as not done, not completed",
      bool(rows) and rows[-1].ended.startswith("not done") and ledger.condition_of(rows[-1].config) == "B",
      str(rows[-1:]))

raise SystemExit(report(min_checks=20))
