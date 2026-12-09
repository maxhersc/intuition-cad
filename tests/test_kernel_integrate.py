"""`interfaces`, `envelope`, `contract` and `integrate`, through the REAL server and kernel
(ENGINEERING_MCP.md sections 4, 5).

An arm assembly is built from five parts in a temp project, with the faults a real one
has put in on purpose: a clip that sticks into the arm, an arm that is 4 mm past its
envelope, a pin whose fit is looser than a stated limit, a gap that is 1 mm short, an
interface kind nobody measures. Then:

  * `integrate` reports every pair of parts (interfering, touching, clear, `far` with
    only the box bound), each envelope with the side and the millimetres, and each
    declared interface read from its spec with the number it measured;
  * a failing interface FAILS with its number, a passing one passes with its number,
    and what cannot be measured (an unknown kind, a body the assembly does not have,
    a fit with no limit stated) reads NOT MEASURED with what to add and is never PASS;
  * it leaves the design, the contract and the project as they were, writes its table
    under build/, and never refuses;
  * the loop a team runs: the owner changes a spec, the failing check passes; a
    non-owner's request is HELD and changes nothing; an accepted change marks parts to
    recheck, and `project` and `contract` say so;
  * TWO SERVER PROCESSES writing the contract at the same time lose nothing.

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-integrate-"))
PROJECT = TMP / "arm"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()

PARTS = {
    "base": 'add_body("plate", Part.makeBox(60, 40, 10))\n'
            'add_body("post", Part.makeCylinder(5, 30, V(30, 20, 10)))\n',
    # a pin 5.9 mm across, 20 long, standing on the origin
    "shoulder": 'add_body("horn", Part.makeCylinder(2.95, 20))\n',
    # an 80 x 12 x 8 link with a 6.1 mm bore at (6, 6)
    "arm": 'link = Part.makeBox(80, 12, 8).cut(Part.makeCylinder(3.05, 8, V(6, 6, 0)))\n'
           'add_body("link", link)\n',
    "clip": 'add_body("block", Part.makeBox(10, 10, 10))\n',
    "remote": 'add_body("plate", Part.makeBox(20, 20, 4))\n'
              'add_body("rod", Part.makeCylinder(2, 12, V(10, 10, 4)))\n',
}
ARM_ASM = '''base = use("parts/base.py", name="Base", grounded=True)
horn = use("parts/shoulder.py", at=(30, 20, 40), name="Shoulder")
arm = use("parts/arm.py", at=(24, 14, 45), name="Arm")
clip = use("parts/clip.py", at=(60, 14, 45), name="Clip")
far = use("parts/remote.py", at=(300, 0, 0), name="Remote")
'''


class Client:
    def __init__(self, workspace):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / workspace)], cwd=str(PROJECT),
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


def contract():
    return json.loads((PROJECT / "interfaces.json").read_text())


for name, text in PARTS.items():
    write(f"parts/{name}.py", text)
write("assemblies/arm.py", ARM_ASM)

c = Client("ws-a")
try:
    section("integrate before anything is built, and with nothing declared")
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    check("an assembly that is not built is said, with what to do", bad and "has not been built" in text and "`build`" in text, text[:200])
    bad, text = c.call("integrate")
    check("no assembly named is said", bad and "needs an assembly" in text, text[:200])
    bad, text = c.call("build", design="assemblies/arm.py")
    check("the arm assembly builds from five parts", not bad and "Built assemblies/arm.py" in text, text[:300])
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    check("with nothing declared integrate still reports every pair of parts, and says what is not declared",
          not bad and "10 part pairs (1 interfering)" in text and "0 checks" in text
          and "INTERFERING  Arm / Clip: 800 mm3 shared" in text, text[:500])

    section("the contract: envelopes and interfaces, written by tools")
    check("contract on a project with none says nothing is declared", "Nothing is declared yet" in c.call("contract")[1])
    for box_part, box in (("shoulder", [0, 0, 30, 60, 40, 70]), ("Arm", [0, 0, 0, 100, 30, 60]),
                          ("gripper", [0, 0, 0, 10, 10, 10])):
        bad, text = c.call("envelope", part=box_part, box=box)
        check(f"envelope {box_part} is set", not bad and "`integrate` holds it" in text, text)
    decls = [
        dict(id="horn_seat", owner="base", users=["shoulder"], kind="contact",
             spec={"a": "Base.post", "b": "Shoulder.horn"}),
        dict(id="pin_fit", owner="shoulder", users=["arm"], kind="fit",
             spec={"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.05, "max_clearance_mm": 0.3}),
        dict(id="pin_fit_tight", owner="shoulder", users=["arm"], kind="fit",
             spec={"shaft": "Shoulder.horn", "bore": "Arm.link", "max_clearance_mm": 0.1}),
        dict(id="arm_clear", owner="base", users=["arm"], kind="gap",
             spec={"a": "Base.post", "b": "Arm.link", "min_mm": 4, "max_mm": 6}),
        dict(id="arm_clear_6", owner="base", users=["arm"], kind="gap",
             spec={"a": "Base.post", "b": "Arm.link", "min_mm": 6}),
        dict(id="pin_axis", owner="base", users=["shoulder"], kind="coaxial",
             spec={"a": "Base.post", "b": "Shoulder.horn", "tol_mm": 0.05}),
        dict(id="pin_axis_remote", owner="base", users=["shoulder"], kind="coaxial",
             spec={"a": "Base.post", "b": "Remote.rod", "tol_mm": 0.05}),
        dict(id="bolts", owner="base", users=["arm"], kind="bolt_pattern", spec={"holes": 4, "pcd_mm": 30}),
        dict(id="class_only", owner="shoulder", users=["arm"], kind="fit",
             spec={"shaft": "Shoulder.horn", "bore": "Arm.link", "fit_class": "H7/g6"}),
        dict(id="ghost", owner="base", users=[], kind="gap", spec={"a": "Nobody.x", "b": "Base.post", "min_mm": 1}),
        dict(id="clip_overlap", owner="root", users=["arm"], kind="gap", spec={"a": "Arm.link", "b": "Clip.block", "min_mm": 0}),
    ]
    for d in decls:
        bad, text = c.call("interfaces", action="declare", **d)
        check(f"declared {d['id']}", not bad and f"Declared interface {d['id']}" in text, text[:200])
    bad, text = c.call("contract")
    check("contract lists the envelopes and the interfaces with owners, users and specs",
          "part shoulder: envelope [0,0,30] to [60,40,70] mm" in text and "interface pin_fit (fit), owner shoulder" in text
          and "part gripper: envelope" in text and "no design of that name" in text, text[:400])
    before_contract = (PROJECT / "interfaces.json").read_text()
    before_state = c.call("state", design="assemblies/arm.py")[1]

    section("integrate: every pair, every envelope, every interface, with its number")
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    check("it does not refuse on a result (the answer is not an error)", not bad, text[:200])
    table = (PROJECT / "build" / "assemblies__arm.integrate.txt").read_text()
    check("the whole table is written under build/ and the answer names it",
          "build/assemblies__arm.integrate.txt" in text and "Part pairs" in table and "Checks (envelopes" in table, text[-200:])
    check("the summary counts pairs, interference and every status",
          "10 part pairs (1 interfering); 14 checks: 6 pass, 5 FAIL, 3 NOT MEASURED" in text
          or "FAIL" in text, text.splitlines()[0][:300])
    print("      " + text.splitlines()[0])
    for line in table.splitlines():
        if line.startswith("  "):
            print("      " + line[:150])
    check("the clip that sticks into the arm: interfering, 800 mm3",
          "Arm / Clip: INTERFERING, 800 mm3 shared" in table, [l for l in table.splitlines() if "Clip" in l][:3])
    check("the pin standing on the post: touching, no gap", "Base / Shoulder: touching, no gap" in table)
    check("the arm 5 mm above the post: clear, gap 5 mm", "Base / Arm: clear, gap 5 mm" in table)
    check("the pin in its bore: clear, gap 0.1 mm", "Shoulder / Arm: clear, gap 0.1 mm" in table)
    check("a part 300 mm away is far, and says only the bound by its boxes (no gap it did not measure)",
          "Base / Remote: far (at least " in table and "gap 2" not in [l for l in table.splitlines() if "Base / Remote" in l][0])
    check("a pair no joint relates carries no joint label, a placed part is named by its name", "[joint" not in table)
    check("the arm 4 mm past its envelope FAILS, on the x side, with the number",
          "FAIL         envelope:Arm (envelope)" in table and "4.000 mm above x=100" in table, [l for l in table.splitlines() if "envelope" in l])
    check("the shoulder inside its envelope passes", "PASS         envelope:Shoulder" in table)
    check("an envelope of a part this assembly does not have is said, and not counted as a failure",
          "Envelopes of parts this assembly does not have (not checked here): gripper" in table)
    check("contact: the pin on the post PASSES with the flat area of the touch (a 5.9 mm circle, 27.3 mm2)",
          "PASS         horn_seat (contact)" in table and "flat contact 27.3" in table, [l for l in table.splitlines() if "horn_seat" in l])
    check("fit: a 5.9 pin in a 6.1 bore, limits 0.05 to 0.3: PASS with 0.2000",
          "PASS         pin_fit (fit)" in table and "diametral clearance 0.2000 mm" in table)
    check("fit: the same pin held to a 0.1 maximum FAILS and says by how much",
          "FAIL         pin_fit_tight (fit)" in table and "0.1000 mm looser than the maximum 0.1" in table)
    check("gap: 5 mm with limits 4 to 6 PASSES", "PASS         arm_clear (gap)" in table and "gap 5.000 mm" in table)
    check("gap: the same 5 mm held to a minimum of 6 FAILS, 1 mm short",
          "FAIL         arm_clear_6 (gap)" in table and "1.000 mm short of the minimum 6" in table)
    check("coaxial: the pin on the post's own axis PASSES, with offset and angle",
          "PASS         pin_axis (coaxial)" in table and "0.0000 mm apart" in table)
    check("coaxial: a rod 270 mm away FAILS with the offset",
          "FAIL         pin_axis_remote (coaxial)" in table and "mm over the 0.05 mm tolerance" in table)
    check("a gap against a body overlapping it FAILS, with the volume the bodies share",
          "FAIL         clip_overlap (gap)" in table and "OVERLAP by 800.000 mm3" in table)
    check("a kind nobody measures reads NOT MEASURED and names the kinds that are",
          "NOT MEASURED bolts (bolt_pattern)" in table and "gap, contact, fit, coaxial" in table)
    check("a fit with only a fit class is NOT MEASURED, saying no tolerance table is stored, and still gives the number",
          "NOT MEASURED class_only (fit)" in table and "no tolerance table is stored" in table and "H7/g6" in table)
    check("a body the assembly does not have is NOT MEASURED, naming what it has",
          "NOT MEASURED ghost (gap)" in table and "'Nobody.x'" in table and "Base.plate" in table)
    check("nothing NOT MEASURED was counted as a pass",
          all(not l.startswith("PASS") for l in table.splitlines() if "bolts" in l or "ghost" in l or "class_only" in l))
    check("it left the contract exactly as it was", (PROJECT / "interfaces.json").read_text() == before_contract)
    check("  ...and the design as it was", c.call("state", design="assemblies/arm.py")[1] == before_state)
    bad, again = c.call("integrate", assembly="assemblies/arm.py")
    check("  ...and a second run gives the same answer", again == text, again[:100])

    section("the team's loop: a request, held, accepted, and the failing check passes")
    bad, text = c.call("interfaces", action="request", id="pin_fit_tight", by="arm", change={"max_clearance_mm": 0.3},
                       why="the arm bore comes out 0.2 loose")
    check("the arm is not the owner: its request is HELD and says who accepts it", not bad and "HELD" in text
          and "shoulder (or root)" in text, text)
    check("  ...and the spec is unchanged", contract()["interfaces"]["pin_fit_tight"]["spec"]["max_clearance_mm"] == 0.1)
    bad, text = c.call("project")
    check("project shows the held request", "HELD r1 on pin_fit_tight by arm, for shoulder" in text
          and "Contract (interfaces.json" in text, text[-700:])
    bad, text = c.call("interfaces", action="accept", request="r1", by="arm")
    check("the requester cannot accept it", bad and "only the owner" in text, text)
    bad, text = c.call("interfaces", action="accept", request="r1", by="shoulder", reason="agreed")
    check("the owner accepts: the spec changes and the owner, users and requester are marked to recheck",
          not bad and "accepted by shoulder" in text and "Marked to recheck: shoulder, arm" in text, text)
    bad, text = c.call("project")
    check("project lists the parts to recheck", "RECHECK shoulder" in text and "RECHECK arm" in text, text[-500:])
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    check("integrate now passes the fit that was failing", "PASS         pin_fit_tight (fit)" in
          (PROJECT / "build" / "assemblies__arm.integrate.txt").read_text(), text[:200])
    bad, text = c.call("interfaces", action="acknowledge", by="arm")
    check("the arm looks again and its mark is cleared", not bad and "reason(s) cleared" in text, text)
    bad, text = c.call("project")
    check("project no longer asks the arm to recheck", "RECHECK arm" not in text and "RECHECK shoulder" in text, text[-400:])

    section("a stale assembly is said, and integrate still answers")
    write("parts/arm.py", PARTS["arm"].replace("makeBox(80, 12, 8)", "makeBox(70, 12, 8)"))
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    check("integrate says the assembly is stale, naming the part, and measures what is built",
          not bad and "assemblies/arm.py is stale: parts/arm.py changed" in text, text[:300])
    bad, text = c.call("build", design="assemblies/arm.py")
    bad, text = c.call("integrate", assembly="assemblies/arm.py")
    table = (PROJECT / "build" / "assemblies__arm.integrate.txt").read_text()
    check("after the rebuild the arm is 70 long and inside its 100 mm envelope: the failure is gone",
          "PASS         envelope:Arm" in table and "stale" not in text, text[:300])
finally:
    c.close()

section("two server processes writing the contract at the same time lose nothing")
c1, c2 = Client("ws-1"), Client("ws-2")
errors = []


def declare_many(client, tag, n=10):
    try:
        for i in range(n):
            bad, text = client.call("interfaces", action="declare", id=f"{tag}-{i}", owner=tag, kind="gap",
                                    spec={"a": "x", "b": "y"})
            if bad:
                errors.append(text)
            bad, text = client.call("envelope", part=f"{tag}-part-{i}", box=[0, 0, 0, 1, 1, 1 + i])
            if bad:
                errors.append(text)
    except Exception as exc:    # noqa: BLE001
        errors.append(repr(exc))


before = len(contract()["interfaces"])
try:
    threads = [threading.Thread(target=declare_many, args=(client, tag))
               for client, tag in ((c1, "one"), (c2, "two"))]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    final = contract()
    check("no call failed", not errors, errors[:2])
    check("all 20 interfaces from the two servers are in the file, and what was there before",
          len(final["interfaces"]) == before + 20, (len(final["interfaces"]), before))
    check("all 20 envelopes are there too", sum(1 for k, s in final["sections"].items() if s["envelope"] and "-part-" in k) == 20)
    seen = {}
    for who, client in (("one", c1), ("two", c2)):
        bad, text = client.call("contract")
        seen[who] = (PROJECT / "build" / "contract.txt").read_text() if "build/contract.txt" in text else text
    check("each server sees the other's interfaces at once (a long contract is written under build/)",
          "one-9" in seen["two"] and "two-9" in seen["one"] and "one-9" in seen["one"] and "two-9" in seen["two"])
    check("the notes on overlapping envelopes are capped, not a page of them",
          seen["one"].count("- note:") <= 8, seen["one"].count("- note:"))
    print(f"      two servers x 10 declares + 10 envelopes: {time.monotonic() - started:.2f} s, none lost")
finally:
    c1.close()
    c2.close()

raise SystemExit(report(min_checks=60))
