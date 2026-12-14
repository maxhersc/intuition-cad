"""The electrical record through the REAL server and kernel (ENGINEERING_MCP.md step 7).

A rig is built in a temp project: a base plate and a servo body placed by an assembly.
`electrical.json` is written by the TOOL (and read back), with a board seated on the plate,
a servo seated inside its own body, an LED floating 20 mm over the plate, a part seated on a
body that does not exist and a part with no seat. Then:

  * `electrical`, `electrical_show`, `power` and `harness` answer with no kernel and no run,
    carry `readOnlyHint` where they only read, and `power` and `harness` give the
    hand-worked numbers (a rail with margin, one over, a straight-line wire length
    sqrt(3^2 + 9^2 + 22^2) = 23.958 mm);
  * `harness` with a built assembly checks each seat body exists in it;
  * `integrate` adds the SEATED check: a board resting on the plate and a servo inside its
    body PASS, an LED 20 mm above FAILS with the number, a seat on a missing body reads NOT
    MEASURED, and a component with no seat is listed (information); nothing refuses, and the
    design and the file are as they were;
  * `bom` lists the electrical components with count, library revision, ratings with their
    sources, a library battery's mass (the entry's) and MISSING for the rest, the total
    INCOMPLETE, and does not add them to the mechanical total;
  * `project` summarises the record: components, rails with their state, open problems.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-electrical-k-"))
PROJECT = TMP / "rig"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()


class Client:
    def __init__(self, workspace):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / workspace), "--tools", "all"], cwd=str(PROJECT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.lock = threading.Lock()
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        with self.lock:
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


def write(rel, text):
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def Q(value, source="datasheet", ref=""):
    return {"value": value, "source": source, **({"ref": ref} if ref else {})}


# a 60 x 40 x 10 plate; a 23 x 12 x 22 servo body placed on it at (10, 10, 10)
write("parts/base.py", 'add_body("plate", Part.makeBox(60, 40, 10))\n')
write("parts/servo.py", 'add_body("body", Part.makeBox(23, 12, 22))\n')
write("assemblies/rig.py", 'base = use("parts/base.py", name="Base", grounded=True)\n'
                           'servo = use("parts/servo.py", at=(10, 10, 10), name="Servo")\n')

c = Client("ws-a")
try:
    section("the tools are offered, and the reads say they only read")
    tools = {t["name"]: t for t in c.send("tools/list")["result"]["tools"]}
    check("electrical, electrical_show, power and harness are offered",
          all(n in tools for n in ("electrical", "electrical_show", "power", "harness")), sorted(tools)[:40])
    check("the three that only read carry readOnlyHint, the writer does not",
          all(tools[n]["annotations"]["readOnlyHint"] is True for n in ("electrical_show", "power", "harness"))
          and tools["electrical"]["annotations"]["readOnlyHint"] is False)
    check("each description stands alone: units, sources, and what an INCOMPLETE is",
          all(w in tools["power"]["description"] for w in ("INCOMPLETE", "never a pass", "Reads only"))
          and "LOWER BOUND" in tools["harness"]["description"]
          and "ampacity" in tools["harness"]["description"]
          and "datasheet | brief | measured | calculated | guess" in tools["electrical"]["description"])

    section("an empty record, then the record written by the tool")
    bad, text = c.call("electrical_show")
    check("nothing recorded yet is said, with what to do", not bad and "Nothing is recorded yet" in text, text)
    bad, text = c.call("power")
    check("power with no rails says how to add one", not bad and "No rails are recorded" in text, text)
    bad, text = c.call("harness")
    check("harness with no wires says how to add one", not bad and "No wires are recorded" in text, text)

    comps = {
        "psu": {"kind": "regulator", "pins": {"OUT": {"role": "power_out"}, "GND": {"role": "ground"}}},
        "board": {"kind": "board", "pins": {"5V": {"role": "power_in", "at": [2, 2, 0]}, "GND": {"at": [2, 4, 0]}},
                  "seat": {"body": "Base.plate", "at": [5, 5, 10], "box": [5, 5, 10, 45, 35, 12]},
                  "ratings": {"supply_v": Q(5, "datasheet", "Raspberry Pi 4 product brief")}},
        "servo": {"kind": "servo", "pins": {"V": {"role": "power_in", "at": [0, 6, 22]}},
                  "seat": {"body": "Servo.body", "at": [20, 16, 20]}, "mass_g": Q(9.0, "datasheet", "SG90 sheet")},
        "led": {"kind": "led", "pins": {"A": {"at": [0, 0, 0]}}, "seat": {"body": "Base.plate", "at": [30, 20, 30]}},
        "hover": {"kind": "board", "pins": {"P": {}}, "seat": {"body": "Base.plate", "box": [5, 5, 20, 15, 15, 22]}},
        "ghost": {"kind": "sensor", "pins": {"S": {"at": [0, 0, 0]}}, "seat": {"body": "Nowhere", "at": [0, 0, 0]}},
        "cell": {"kind": "battery", "part": "iec-6lr61-9v", "count": 2, "pins": {"P": {}},
                 "ratings": {"capacity_mah": Q(550)}},
        "loose": {"kind": "sensor", "pins": {"S": {}}},
    }
    for cid, data in comps.items():
        bad, text = c.call("electrical", action="add", what="component", id=cid, data=data)
        check(f"component {cid} is added", not bad and text.startswith(f"Added component {cid}"), text)
    # board.5V is at (5,5,10) + (2,2,0) = (7,7,10); servo.V at (20,16,20) + (0,6,22) = (20,22,42)
    # distance = sqrt(13^2 + 15^2 + 32^2) = sqrt(169 + 225 + 1024) = sqrt(1418) = 37.656
    bad, text = c.call("electrical", action="add", what="wire", id="w1",
                       data={"from": "board.5V", "to": "servo.V", "gauge": {"mm2": 0.5}, "route_mm": 30})
    check("a wire is added", not bad, text)
    bad, text = c.call("electrical", action="add", what="rail", id="5v", data={
        "voltage": Q(5), "supply": {"pin": "psu.OUT", "max_current": Q(3.0)},
        "loads": [{"pin": "board.5V", "typ": Q(0.6), "max": Q(1.2), "duty": Q(1.0, "brief")},
                  {"pin": "servo.V", "typ": Q(0.2), "max": Q(1.0), "duty": Q(0.5, "brief")}]})
    check("a rail with margin is added", not bad, text)
    bad, text = c.call("electrical", action="add", what="rail", id="vbat", data={
        "voltage": Q(7.4), "supply": {"pin": "cell.P", "max_current": Q(1.0)},
        "loads": [{"pin": "servo.V", "typ": Q(0.5), "max": Q(1.5), "duty": Q(0.4, "brief")}]})
    check("a rail over its supply is added", not bad, text)
    bad, text = c.call("electrical", action="connect", net="LONE", pins=["led.A"])
    check("a net with one pin is kept and named", not bad and "net LONE has 1 pin" in text, text)
    saved = json.loads((PROJECT / "electrical.json").read_text())
    check("electrical.json is plain JSON with all of it", len(saved["components"]) == 8 and "5v" in saved["rails"]
          and saved["harness"]["wires"]["w1"]["route_mm"] == 30, list(saved))
    bad, text = c.call("electrical_show")
    check("electrical_show lists components, seats, rails and the open problems",
          not bad and "- board: board" in text and "seat on Base.plate" in text and "rail 5v: 5 V (datasheet)" in text
          and "Open problems" in text, text[:600])

    section("power: hand-worked, no kernel")
    bad, text = c.call("power")
    # 5v: peak 1.2 + 1.0 = 2.2 A, average 0.6 + 0.2*0.5 = 0.7 A, margin 0.8; 11 W and 3.5 W
    check("the rail with margin: OK, 2.2 A peak against 3 A, margin +0.800 A, 11 W",
          not bad and "Rail 5v" in text and "peak load 2.2 A, average load 0.7 A" in text
          and "margin at peak +0.800 A (under the supply)" in text and "11.000 W at peak" in text, text)
    # vbat: peak 1.5 A against 1.0 A: OVER by 0.5; battery: 550 mAh / (0.5*0.4 = 0.2 A) = 2.75 h; floor 550/1500 = 0.367 h
    check("the rail over its supply: OVER by 0.500 A", "Rail vbat (7.4 V (datasheet)), supply cell.P: OVER" in text
          and "-0.500 A" in text, text)
    check("the battery's run time: 550 mAh at 0.2 A average is 2.75 h, at least 0.37 h at the maximums",
          "run time 2.75 h at the average draw 0.2 A" in text and "at least 0.37 h" in text, text)
    bad, one = c.call("power", rail="5v")
    check("power with a rail named reads only that rail", "Rail 5v" in one and "Rail vbat" not in one, one)
    bad, text = c.call("power", rail="nope")
    check("an unknown rail is said, with the rails", bad and "no rail 'nope'" in text and "5v" in text, text)

    section("harness: a straight line measured from the pins' places")
    bad, text = c.call("harness")
    check("w1: sqrt(13^2 + 15^2 + 32^2) = 37.66 mm, labelled a lower bound",
          not bad and "at least 37.66 mm (straight line)" in text and "LOWER BOUND" in text, text)
    check("the stated route 30 mm is shorter than the straight line: IMPOSSIBLE, by 7.66 mm",
          "IMPOSSIBLE, 7.66 mm shorter" in text, text)
    check("no ampacity was given, so the gauge is not compared and the current is shown",
          "no ampacity given" in text and "up to 1.2 A (load board.5V maximum on rail 5v)" in text, text)
    check("with no assembly named it says seats are not checked against a body", "NOT checked" in text, text)
    bad, text = c.call("harness", assembly="assemblies/rig.py")
    check("a named assembly that is not built says to build it", bad and "has not been built" in text, text)
    bad, text = c.call("build", design="assemblies/rig.py")
    check("the rig builds", not bad and "Built assemblies/rig.py" in text, text[:200])
    bad, text = c.call("harness", assembly="assemblies/rig.py")
    check("with the built assembly: the same 37.66 mm, both seat bodies exist",
          not bad and "at least 37.66 mm" in text and "Seats are checked against the built" in text, text)
    c.call("electrical", action="set", path="components.servo.seat.body", value="Missing.body")
    bad, text = c.call("harness", assembly="assemblies/rig.py")
    check("a wire whose seat body the assembly lacks is NOT MEASURED, naming the body",
          "NOT MEASURED" in text and "'Missing.body', which the assembly does not have" in text, text)
    c.call("electrical", action="set", path="components.servo.seat.body", value="Servo.body")

    section("integrate: the seated check")
    before_state = c.call("state", design="assemblies/rig.py")[1]
    before_file = (PROJECT / "electrical.json").read_text()
    bad, text = c.call("integrate", assembly="assemblies/rig.py")
    table = (PROJECT / "build" / "assemblies__rig.integrate.txt").read_text()
    check("it does not refuse on a result", not bad, text[:300])
    print("      " + text.splitlines()[0])
    check("the board resting on the plate: PASS, with how much of its box is inside",
          "PASS         seated:board (seated)" in table and "origin [5.0, 5.0, 10.0] is" in table, table)
    check("the servo's origin inside its own body: PASS",
          "PASS         seated:servo (seated)" in table and "inside Servo.body" in table, table)
    check("the LED 20 mm over the plate: FAIL with the number and the allowance",
          "FAIL         seated:led (seated)" in table and "20.000 mm from Base.plate" in table
          and "0.5 mm allowed" in table, [ln for ln in table.splitlines() if "seated:led" in ln])
    check("a box floating 10 mm over the plate: FAIL with the distance the kernel measured",
          "FAIL         seated:hover (seated)" in table and "box is 10.000 mm from Base.plate" in table,
          [ln for ln in table.splitlines() if "seated:hover" in ln])
    check("a seat on a body the assembly lacks: NOT MEASURED naming what it has",
          "NOT MEASURED seated:ghost (seated)" in table and "Nowhere" in table
          and "Base.plate" in table, [ln for ln in table.splitlines() if "seated:ghost" in ln])
    check("a component with no seat is listed as unseated (information), not a result",
          "not seated on any body (information; give them a `seat` in electrical.json): psu, cell, loose" in table
          and "seated:psu" not in table, table[-400:])
    check("the design and the electrical file are exactly as they were",
          c.call("state", design="assemblies/rig.py")[1] == before_state
          and (PROJECT / "electrical.json").read_text() == before_file)
    c.call("electrical", action="set", path="components.led.seat.tol_mm", value=25)
    bad, text = c.call("integrate", assembly="assemblies/rig.py")
    check("the seat's own tolerance counts: 25 mm lets the LED pass", "FAIL         seated:led" not in
          (PROJECT / "build" / "assemblies__rig.integrate.txt").read_text())
    (PROJECT / "electrical.json").write_text("{ not json")
    bad, text = c.call("integrate", assembly="assemblies/rig.py")
    check("an electrical file that is broken is said in the report, nothing is overwritten, integrate does not fail",
          not bad and "the seated check was not made" in (PROJECT / "build" / "assemblies__rig.integrate.txt").read_text()
          and (PROJECT / "electrical.json").read_text() == "{ not json")
    (PROJECT / "electrical.json").write_text(before_file)

    section("bom: the electrical section")
    bad, text = c.call("bom", assembly="assemblies/rig.py")
    check("the answer carries the electrical lines and its own INCOMPLETE total, not added to the mechanical one",
          not bad and "Electrical components: 9 in 8 lines; mass INCOMPLETE" in text
          and "names its `body` is counted once, in the tables below, and left out of this" in text, text)
    md = (PROJECT / "build" / "bom.md").read_text()
    # cell: library mass_typ 45 g x 2 = 90 g; servo 9 g x 1; the rest MISSING
    check("the markdown lists count, library revision, rating sources and the entry's mass for the battery",
          "| 2 | cell | battery | iec-6lr61-9v | IEC designation 6LR61" in md and "| 90.00 |" in md
          and "library iec-6lr61-9v mass_typ" in md and "pwr-energizer-522" in md and "supply_v = 5 (datasheet)" in md, md)
    check("a stated mass is used (9 g) and the rest are MISSING, not 0", "| 9.00 | 9.00 |" in md and "MISSING" in md)
    check("the electrical total is a lower bound, 99 g", "INCOMPLETE: at least 99.00 g" in md, md)
    csv_text = (PROJECT / "build" / "bom.csv").read_text()
    check("the CSV has electrical rows and an electrical TOTAL that says INCOMPLETE",
          "electrical:battery" in csv_text and "TOTAL electrical" in csv_text and "INCOMPLETE" in csv_text.splitlines()[-1],
          csv_text.splitlines()[-1])

    section("project summarises the record")
    bad, text = c.call("project")
    check("project lists components, nets, rails with their margin state and the open problems",
          not bad and "Electrical (electrical.json): 8 components" in text and "rail 5v: OK: peak load 2.2 A" in text
          and "rail vbat: OVER" in text and "battery cell:" in text and "not seated on a body:" in text, text)
finally:
    c.close()

raise SystemExit(report(min_checks=40))
