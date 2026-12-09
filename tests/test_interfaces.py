"""The project's contract as a file, and what `integrate` reads against it (no kernel).

`project_contract.py` keeps `contract.py`'s record (one owner per interface, held
requests, rechecks, envelopes) in `interfaces.json`, safe for several PROCESSES;
`integrate_checks.py` reads each declared interface against numbers a kernel
measured, which here a scripted `measure` supplies.

  * the contract's own rules hold through the file: the owner changes its
    interface at once, anyone else's request is HELD with a sentence saying who
    can accept, only the owner or the root decides, an accepted change marks the
    owner, its users and the requester for recheck, and `acknowledge` clears it;
  * the harness informs: an unknown owner is declared and flagged, a request with
    no `by` is recorded as `unnamed` and says so, a name that is no design is
    flagged; only an impossible change says so and changes nothing;
  * the file is written whole and atomically, an edit made by hand survives, a
    file that is not JSON is never overwritten;
  * TWO PROCESSES (six, in fact) racing writes to one project lose none of them;
  * `integrate_checks`: each kind passes and fails with the number, and an
    interface that cannot be measured reads NOT MEASURED with what to add, never
    PASS.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import integrate_checks as ic
import project_contract as pc
from contract import Contract

TMP = Path(tempfile.mkdtemp(prefix="athena-interfaces-"))
PROJECT = TMP / "arm"
(PROJECT / "parts").mkdir(parents=True)
for name in ("shoulder", "arm", "base"):
    (PROJECT / "parts" / f"{name}.py").write_text("P = {}\n")


def run(**args):
    return pc.run(PROJECT, args)


def data():
    return json.loads((PROJECT / "interfaces.json").read_text())


section("an empty project has no contract file, and says how to start")
text, bad = run(action="list")
check("list says nothing is declared and does not write a file",
      not bad and "Nothing is declared yet" in text and not (PROJECT / "interfaces.json").exists(), text)
check("project's summary of it is nothing", pc.summary(PROJECT) == [])

section("declare: one owner, its users, a kind and a spec of numbers")
text, bad = run(action="declare", id="shoulder.servo", owner="shoulder", users=["arm", "base"],
                kind="fit", says="the servo's horn in the arm's bore",
                spec={"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.05})
check("declared, with its owner and who may change it", not bad and "Declared interface shoulder.servo" in text
      and "owner shoulder" in text and "Only shoulder (or root) can accept" in text, text)
saved = data()
check("it is in interfaces.json, in plain JSON a client can read",
      saved["interfaces"]["shoulder.servo"]["owner"] == "shoulder"
      and saved["interfaces"]["shoulder.servo"]["users"] == ["arm", "base"]
      and saved["format"] == 1 and saved["version"] == 2, saved)
check("the owner and the users became parts of the contract", set(saved["sections"]) == {"shoulder", "arm", "base"})
text, bad = run(action="declare", id="shoulder.servo", owner="arm")
check("declaring an id that exists changes nothing and says to request instead",
      bad and "already exists (owner shoulder)" in text and data()["interfaces"]["shoulder.servo"]["owner"] == "shoulder", text)
text, bad = run(action="declare", id="x", kind="gap")
check("an interface with no owner is said to need one", bad and "needs an `owner`" in text, text)
text, bad = run(action="declare", id="mount", owner="gripper", users="arm base", kind="coaxial")
check("an owner that is no design here is declared anyway and FLAGGED, and users may be a string",
      not bad and "Declared anyway" in text and "gripper (no design of that name" in text
      and data()["interfaces"]["mount"]["users"] == ["arm", "base"], text)
text, bad = run(action="declare", id="loose", owner="root", spec={"x": 1})
check("an interface with no kind is declared, and says integrate will not measure it",
      not bad and "no `kind`" in text and "NOT MEASURED" in text, text)
check("the root can own one with no flag", "no design of that name" not in text)

section("request: only the owner's own change is applied at once")
text, bad = run(action="request", id="shoulder.servo", by="shoulder", change={"min_clearance_mm": 0.1},
                why="tighter horn")
check("the owner's request is accepted at once, and marks the owner and every user to recheck",
      not bad and "accepted at once" in text and "min_clearance_mm" in text
      and data()["interfaces"]["shoulder.servo"]["spec"]["min_clearance_mm"] == 0.1, text)
check("  ...the owner, the users and nobody else are marked", set(data()["recheck"]) == {"shoulder", "arm", "base"}, data()["recheck"])
before = data()["interfaces"]["shoulder.servo"]["spec"]
text, bad = run(action="request", id="shoulder.servo", by="arm", change={"max_clearance_mm": 0.3},
                why="the arm bore is 0.25 larger")
check("anyone else's request is HELD, saying who can accept it and how",
      not bad and "HELD" in text and "shoulder (or root)" in text
      and "interfaces accept request=r2 by=shoulder" in text, text)
check("  ...and the spec is not touched", data()["interfaces"]["shoulder.servo"]["spec"] == before)
check("  ...the held request is in the file", [r for r in data()["requests"] if r["status"] == "held"][0]["by"] == "arm")
text, bad = run(action="request", id="shoulder.servo", change={"max_clearance_mm": 0.4})
check("a request with no `by` is recorded as unnamed and says to name who asked",
      not bad and "unnamed" in text and "say who you are with `by`" in text
      and data()["requests"][-1]["by"] == "unnamed", text)
text, bad = run(action="request", id="nothere", by="arm", change={"a": 1})
check("a request on an interface that is not there says which exist and changes nothing",
      bad and "no interface 'nothere'" in text and "shoulder.servo" in text, text)
text, bad = run(action="request", id="shoulder.servo", by="arm", change={})
check("an empty change is said, nothing recorded", bad and "`change` must be an object" in text, text)
text, bad = run(action="request", id="shoulder.servo", by="wrist", change={"min_clearance_mm": 0.2})
check("a requester that is no design is held and flagged", not bad and "HELD" in text
      and "'wrist' is no design" in text, text)

section("accept and reject: the owner or the root, nobody else")
text, bad = run(action="accept", request="r2", by="arm")
check("the requester cannot accept its own request: told who can, nothing changed",
      bad and "only the owner of 'shoulder.servo' (shoulder) or the root can decide" in text
      and data()["interfaces"]["shoulder.servo"]["spec"] == before, text)
text, bad = run(action="accept", request="r2")
check("no `by` is asked for, not guessed", bad and "say who you are" in text and "Nothing was changed" in text, text)
text, bad = run(action="reject", request="r3", by="shoulder", reason="not now")
check("the owner rejects: the reason is kept and the spec is unchanged", not bad and "rejected by shoulder" in text
      and data()["interfaces"]["shoulder.servo"]["spec"] == before, text)
text, bad = run(action="accept", request="r2", by="shoulder", reason="fine")
check("the owner accepts: the spec changes and everyone concerned is marked",
      not bad and "accepted by shoulder" in text and data()["interfaces"]["shoulder.servo"]["spec"]["max_clearance_mm"] == 0.3
      and "arm" in text, text)
text, bad = run(action="accept", request="r2", by="root")
check("a request already decided says so", bad and "already accepted" in text, text)
text, bad = run(action="accept", request="r99", by="root")
check("a request that is not there says so", bad and "no request 'r99'" in text, text)
text, bad = run(action="request", id="mount", by="arm", change={"tol_mm": 0.1})
held_id = data()["requests"][-1]["id"]
check("a held request shows in project's summary until decided",
      any(f"HELD {held_id} on mount by arm, for gripper" in l for l in pc.summary(PROJECT)), pc.summary(PROJECT))
text2, bad2 = run(action="accept", request=held_id, by="root", reason="root may always decide")
check("the root can decide any request", not bad2 and "accepted by root" in text2, (text, text2))
check("  ...and it is gone from the held list", not any(f"HELD {held_id}" in l for l in pc.summary(PROJECT)))

section("recheck: marked by an accepted change, cleared by acknowledge")
check("the owner, the users and the requester are marked", {"shoulder", "arm", "base"} <= set(data()["recheck"]))
summary = pc.summary(PROJECT)
check("project's summary lists the parts to recheck and the counts",
      any("RECHECK arm" in l for l in summary) and "interfaces" in summary[0], summary)
text, bad = run(action="acknowledge", by="arm")
check("a part looks again: its reasons are cleared and no one else's", not bad and "reason(s) cleared" in text
      and "arm" not in data()["recheck"] and "shoulder" in data()["recheck"], text)
text, bad = run(action="acknowledge", by="arm")
check("acknowledging twice has nothing to clear", not bad and "nothing to recheck" in text, text)
text, bad = run(action="acknowledge")
check("acknowledge with no `by` asks whose", bad and "Whose recheck" in text, text)

section("envelope: a part's allowed box")
text, bad = pc.set_envelope(PROJECT, {"part": "shoulder", "box": {"min": [0, 0, 0], "max": [80, 60, 90]}})
check("an envelope is set and said", not bad and "shoulder may occupy [0,0,0] to [80,60,90]" in text, text)
text, bad = pc.set_envelope(PROJECT, {"part": "arm", "box": [70, 0, 0, 200, 60, 40]})
check("six numbers are a box too, and an overlap with another envelope is noted, not refused",
      not bad and "arm may occupy [70,0,0] to [200,60,40]" in text and "overlap by 10.0 x 60.0 x 40.0" in text, text)
text, bad = pc.set_envelope(PROJECT, {"part": "arm", "box": {"min": [0, 0, 0], "max": [0, 5, 5]}})
check("a box with no volume is said, and the old envelope stays",
      bad and "no volume" in text and data()["sections"]["arm"]["envelope"]["max"] == [200.0, 60.0, 40.0], text)
text, bad = pc.set_envelope(PROJECT, {"part": "arm"})
check("a missing box is said", bad and "needs `box`" in text, text)
text, bad = pc.set_envelope(PROJECT, {"part": "arm", "box": None})
check("null clears it", not bad and "cleared" in text and data()["sections"]["arm"]["envelope"] is None, text)
text, bad = pc.set_envelope(PROJECT, {"part": "ghostpart", "box": [0, 0, 0, 1, 1, 1]})
check("an envelope for a part that is no design is set and flagged", not bad and "no design of that name" in text, text)

section("the file: whole, readable, and the person's edits survive")
text, bad = run(action="list")
check("list shows the parts, interfaces, envelopes, recheck and notes the file holds",
      not bad and "part shoulder: envelope [0,0,0] to [80,60,90] mm" in text and "interface shoulder.servo (fit)" in text
      and "RECHECK shoulder" in text, text[:400])
raw = data()
raw["interfaces"]["by_hand"] = {"owner": "base", "kind": "gap", "users": ["arm"], "spec": {"a": "Base.p", "b": "Arm.l", "min_mm": 1}}
raw["people_note"] = "kept"
(PROJECT / "interfaces.json").write_text(json.dumps(raw))
text, bad = run(action="request", id="by_hand", by="base", change={"min_mm": 2})
check("an interface the client wrote with its own tools is a real interface (the owner changes it)",
      not bad and data()["interfaces"]["by_hand"]["spec"]["min_mm"] == 2, text)
check("  ...and a top-level key of the person's own is kept when the file is written back", data().get("people_note") == "kept")
(PROJECT / "interfaces.json").write_text("{not json")
text, bad = run(action="declare", id="z", owner="base")
check("a file that is not JSON is never overwritten: the answer says where and nothing is written",
      bad and "not valid JSON" in text and "nothing was changed" in text
      and (PROJECT / "interfaces.json").read_text() == "{not json", text)
text, bad = run(action="list")
check("reading it says the same", bad and "not valid JSON" in text, text)
check("the summary says so too", pc.summary(PROJECT)[0].startswith("Contract: interfaces.json is not valid JSON"))
(PROJECT / "interfaces.json").write_text(json.dumps({"interfaces": {"ok": {"owner": "base", "kind": "gap"},
                                                                    "": {"owner": "x"}, "nowner": {"kind": "gap"}},
                                                    "requests": [{"nonsense": 1}], "sections": {"": {}}}))
text, bad = run(action="list")
check("a hand-made file with bad pieces keeps the good ones and names what it dropped",
      not bad and "interface ok (gap)" in text and "interface nowner (gap), owner root" in text
      and "was dropped" in text, text)
text, bad = run(action="bogus")
check("an unknown action lists the actions", bad and "list, declare, request, accept, reject, acknowledge" in text, text)
check("the Contract's tolerant read never raises", Contract.restore("not a dict")[1] != []
      and Contract.restore({"interfaces": 5, "requests": "x", "recheck": []})[0].interfaces == {})

section("several PROCESSES writing at once lose nothing")
RACE = TMP / "race"
(RACE / "parts").mkdir(parents=True)
for name in ("alpha", "beta"):
    (RACE / "parts" / f"{name}.py").write_text("P = {}\n")
pc.run(RACE, {"action": "declare", "id": "shared", "owner": "alpha", "users": ["beta"], "kind": "gap",
              "spec": {"a": "A.x", "b": "B.y", "min_mm": 1}})
WORKERS, EACH = 6, 8
CHILD = f"""
import sys, os, time
sys.path.insert(0, {str(ROOT)!r})
import project_contract as pc
from pathlib import Path
project, me, go = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
if os.environ.get("RACE_NO_LOCK") == "1":
    import contextlib
    pc.locked = lambda *a, **k: contextlib.nullcontext()
while not go.exists():
    time.sleep(0.001)
for i in range({EACH}):
    pc.run(project, {{"action": "declare", "id": f"{{me}}-{{i}}", "owner": me, "kind": "gap"}})
    pc.run(project, {{"action": "request", "id": "shared", "by": me, "change": {{f"k_{{me}}_{{i}}": i}}}})
    pc.set_envelope(project, {{"part": f"{{me}}-part-{{i}}", "box": [0, 0, 0, 1 + i, 1, 1]}})
"""


def race(folder, no_lock=False):
    go = TMP / f"go-{folder.name}-{no_lock}"
    env = {**os.environ, "RACE_NO_LOCK": "1" if no_lock else "0"}
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, str(folder), f"w{n}", str(go)], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for n in range(WORKERS)]
    time.sleep(0.5)
    go.write_text("go")
    outs = [p.communicate(timeout=120) for p in procs]
    return [p.returncode for p in procs], outs


started = time.monotonic()
codes, outs = race(RACE)
elapsed = time.monotonic() - started
final = json.loads((RACE / "interfaces.json").read_text())
check("every process finished cleanly", codes == [0] * WORKERS, [o[1][-300:] for o in outs if o[1]])
check(f"all {WORKERS * EACH} declared interfaces are in the file (and the one that was there)",
      len(final["interfaces"]) == WORKERS * EACH + 1, len(final["interfaces"]))
check(f"all {WORKERS * EACH} change requests are there, each with its own id",
      len(final["requests"]) == WORKERS * EACH and len({r["id"] for r in final["requests"]}) == WORKERS * EACH,
      (len(final["requests"]), len({r["id"] for r in final["requests"]})))
check("  ...and every one of them was applied to the shared spec by its requester, who owns none of it HELD",
      sum(1 for r in final["requests"] if r["status"] == "held") == WORKERS * EACH
      and set(final["interfaces"]["shared"]["spec"]) == {"a", "b", "min_mm"}, final["interfaces"]["shared"]["spec"])
check(f"all {WORKERS * EACH} envelopes are there", sum(1 for s in final["sections"].values() if s["envelope"]) == WORKERS * EACH)
check("the version counted every declare exactly once", final["version"] == 1 + (WORKERS * EACH) + 1, final["version"])
check("the file is valid JSON the contract can read back with no notes",
      Contract.restore(final)[1] == [], Contract.restore(final)[1][:3])
print(f"      {WORKERS} processes x {EACH} rounds of declare + request + envelope: {elapsed:.2f} s, none lost")
check("the lock file is under build/, which is gitignored", (RACE / "build" / "interfaces.lock").exists())

section("several THREADS of one server (it answers calls concurrently) lose nothing either")
THREADS = TMP / "threads"
(THREADS / "parts").mkdir(parents=True)
import threading  # noqa: E402


def hammer(n):
    for i in range(10):
        pc.run(THREADS, {"action": "declare", "id": f"t{n}-{i}", "owner": f"t{n}", "kind": "gap"})


workers = [threading.Thread(target=hammer, args=(n,)) for n in range(8)]
for t in workers:
    t.start()
for t in workers:
    t.join()
check("80 declares from 8 threads are all in the file",
      len(json.loads((THREADS / "interfaces.json").read_text())["interfaces"]) == 80)

section("a lock held by someone else is waited for, then said")
held = pc.locked(RACE)
held.__enter__()
try:
    started = time.monotonic()
    try:
        with pc.locked(RACE, seconds=0.3):
            waited = "got it"
    except pc.ContractFileError as exc:
        waited = str(exc)
    check("a second writer waits for the lock, then says the file is being written",
          "being written by another process" in waited and time.monotonic() - started >= 0.3, waited)
finally:
    held.__exit__(None, None, None)
with pc.locked(RACE, seconds=0.3):
    got = True
check("  ...and gets it once it is released", got)

# ── integrate_checks, with a scripted kernel ────────────────────────────────

BODIES = ["Base.plate", "Base.post", "Shoulder.horn", "Arm.link", "Arm.cap"]
PARTS = {"Base": ["Base.plate", "Base.post"], "Shoulder": ["Shoulder.horn"], "Arm": ["Arm.link", "Arm.cap"]}


def cyl(kind, dia, axis=(0, 0, 1), point=(0, 0, 0), area=100.0, length=10.0):
    return {"kind": kind, "diameter_mm": dia, "radius_mm": dia / 2, "axis": list(axis),
            "point_mm": list(point), "area_mm2": area, "length_mm": length}


class Kernel:
    """A scripted measure(): canned answers by query and bodies."""

    def __init__(self):
        self.distance = {}
        self.cylinders = {}
        self.area = {}
        self.calls = []

    def __call__(self, query, **args):
        self.calls.append((query, args))
        if query == "distance":
            key = (args["a"], args["b"])
            if key not in self.distance and key[::-1] in self.distance:
                key = key[::-1]
            if key not in self.distance:
                raise RuntimeError(f"no body named {args['a']!r}")
            d, rel, vol = self.distance[key]
            return {"distance_mm": d, "relation": rel, **({"overlap_mm3": vol} if vol else {})}
        if query == "cylinders":
            return {"body": args["body"], "cylinders": self.cylinders.get(args["body"], [])}
        if query == "contact_area":
            area, curved = self.area.get((args["a"], args["b"]), (0.0, False))
            return {"area_mm2": area, "curved_contact": curved}
        raise RuntimeError(f"no measurement {query}")


K = Kernel()
SCENE = ic.Scene(BODIES, PARTS, K)


def go(kind, spec, iid="i", says=""):
    return ic.check_interface(iid, {"kind": kind, "spec": spec, "says": says}, SCENE)


section("integrate_checks: kinds that cannot be measured are NOT MEASURED, with what to add")
r = go("", {"a": "Base.plate"})
check("no kind: NOT MEASURED, naming the kinds", r.status == ic.NOT_MEASURED and "gap" in r.reason and "coaxial" in r.reason, r.reason)
r = go("bolt_pattern", {"holes": 4})
check("a kind integrate does not measure: NOT MEASURED, never PASS",
      r.status == ic.NOT_MEASURED and "bolt_pattern" in r.reason and "gap, contact, fit, coaxial" in r.reason, r.reason)
r = go("gap", {"a": "Nope.x", "b": "Base.plate", "min_mm": 1})
check("a body the assembly does not have: NOT MEASURED, naming what it has",
      r.status == ic.NOT_MEASURED and "`a` is 'Nope.x'" in r.reason and "Base.plate" in r.reason, r.reason)
r = go("gap", {"b": "Base.plate", "min_mm": 1})
check("a spec missing a name: NOT MEASURED, saying which", r.status == ic.NOT_MEASURED and "no `a`" in r.reason, r.reason)

section("integrate_checks: gap")
K.distance[("Base.post", "Arm.link")] = (2.5, "apart", 0)
r = go("gap", {"a": "Base.post", "b": "Arm.link", "min_mm": 1.0, "max_mm": 3.0})
check("a gap inside its limits passes, with the number", r.status == ic.PASS and "2.500 mm" in r.measured, r.measured)
r = go("gap", {"a": "Base.post", "b": "Arm.link", "min_mm": 3.0})
check("a gap below its minimum FAILS with how far short", r.status == ic.FAIL and "0.500 mm short of the minimum 3" in r.measured, r.measured)
r = go("gap", {"a": "Base.post", "b": "Arm.link", "max_mm": 2.0})
check("a gap over its maximum FAILS with how far over", r.status == ic.FAIL and "0.500 mm over the maximum 2" in r.measured, r.measured)
r = go("gap", {"a": "Base.post", "b": "Arm.link"})
check("a gap with no limit stated is NOT MEASURED with the number it did measure",
      r.status == ic.NOT_MEASURED and "no `min_mm` or `max_mm`" in r.reason and "2.500" in r.measured, (r.reason, r.measured))
K.distance[("Base.plate", "Arm.cap")] = (0.0, "overlapping", 4.2)
r = go("gap", {"a": "Base.plate", "b": "Arm.cap", "min_mm": 0})
check("bodies that overlap FAIL a gap, with the volume", r.status == ic.FAIL and "OVERLAP by 4.200 mm3" in r.measured, r.measured)
K.distance[("Base.plate", "Arm.cap")] = (5.0, "apart", 0)
K.distance[("Base.plate", "Arm.link")] = (9.0, "apart", 0)
K.distance[("Base.post", "Arm.cap")] = (1.5, "apart", 0)
r = go("gap", {"a": "Base", "b": "Arm", "min_mm": 1.0})
check("naming a part measures every body of it and takes the least gap (Base to Arm: 1.5, post to cap)",
      r.status == ic.PASS and "1.500 mm (Base.post to Arm.cap)" in r.measured, r.measured)
r = go("gap", {"a": "Base.post", "b": "Base.post", "min_mm": 1})
check("a body against itself is said", r.status == ic.NOT_MEASURED and "same body" in r.reason, r.reason)
r = go("gap", {"a": "Shoulder.horn", "b": "Base.post", "min_mm": 1})
check("a kernel that cannot answer is NOT MEASURED with its sentence, not an exception",
      r.status == ic.NOT_MEASURED and "could not measure" in r.reason, r.reason)

section("integrate_checks: contact")
K.distance[("Base.plate", "Base.post")] = (0.0, "touching", 0)
K.area[("Base.plate", "Base.post")] = (78.5, False)
r = go("contact", {"a": "Base.plate", "b": "Base.post"})
check("bodies that touch PASS and report the flat contact area", r.status == ic.PASS and "flat contact 78.50 mm2" in r.measured, r.measured)
r = go("contact", {"a": "Base.plate", "b": "Base.post", "min_area_mm2": 100})
check("a stated minimum area FAILS when the flat contact is short of it", r.status == ic.FAIL and "short of the 100 mm2" in r.measured, r.measured)
r = go("contact", {"a": "Base.plate", "b": "Base.post", "min_area_mm2": 50})
check("  ...and passes when it is met", r.status == ic.PASS and "at least 50 mm2" in r.measured, r.measured)
K.area[("Base.plate", "Base.post")] = (0.0, True)
r = go("contact", {"a": "Base.plate", "b": "Base.post", "min_area_mm2": 50})
check("a curved contact's area is not measured: with a minimum stated it is NOT MEASURED, never PASS",
      r.status == ic.NOT_MEASURED and "curved face touches" in r.reason, r.reason)
r = go("contact", {"a": "Base.post", "b": "Arm.link"})
check("bodies 2.5 mm apart FAIL contact with the distance", r.status == ic.FAIL and "2.500 mm apart" in r.measured, r.measured)
K.distance[("Shoulder.horn", "Arm.cap")] = (0.0, "overlapping", 1.5)
r = go("contact", {"a": "Shoulder.horn", "b": "Arm.cap"})
check("bodies that overlap FAIL contact: they interpenetrate", r.status == ic.FAIL and "interpenetrate" in r.measured, r.measured)

section("integrate_checks: fit (diametral clearance of a shaft in its bore)")
K.cylinders["Shoulder.horn"] = [cyl("shaft", 5.9, point=(10, 10, 0))]
K.cylinders["Arm.link"] = [cyl("bore", 6.1, point=(10, 10, 0)), cyl("bore", 3.0, axis=(1, 0, 0), point=(0, 5, 5))]
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.05, "max_clearance_mm": 0.3})
check("a 5.9 pin in a 6.1 bore: clearance 0.2000, inside the limits, PASS",
      r.status == ic.PASS and "diametral clearance 0.2000 mm" in r.measured, r.measured)
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.25})
check("tighter than the minimum FAILS with how much", r.status == ic.FAIL and "0.0500 mm tighter than the minimum 0.25" in r.measured, r.measured)
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "max_clearance_mm": 0.1})
check("looser than the maximum FAILS", r.status == ic.FAIL and "looser than the maximum 0.1" in r.measured, r.measured)
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "fit_class": "H7/g6"})
check("a fit class alone is NOT MEASURED: no tolerance table is stored, so it is echoed and never computed",
      r.status == ic.NOT_MEASURED and "no tolerance table" in r.reason and "H7/g6" in r.measured and "0.2000" in r.measured, (r.reason, r.measured))
K.cylinders["Arm.link"] = [cyl("bore", 5.8, point=(10, 10, 0))]
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": -0.2, "max_clearance_mm": -0.05})
check("a bore smaller than the shaft is an interference, and its limits may be negative",
      r.status == ic.PASS and "an interference" in r.measured and "-0.1000" in r.measured, r.measured)
K.cylinders["Arm.link"] = [cyl("bore", 6.1, point=(14, 10, 0))]
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.05})
check("a bore 4 mm off the shaft's axis FAILS, naming the offset (it does not pair them anyway)",
      r.status == ic.FAIL and "4.000 mm off its axis" in r.measured, r.measured)
K.cylinders["Arm.link"] = [cyl("bore", 6.1, point=(10, 10, 0)), cyl("bore", 8.0, point=(10, 10, 0))]
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "min_clearance_mm": 0.05})
check("two coaxial bores (a counterbore) with no `bore_dia_mm`: NOT MEASURED, asking which",
      r.status == ic.NOT_MEASURED and "bore_dia_mm" in r.reason, r.reason)
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "bore_dia_mm": 6.1, "min_clearance_mm": 0.05})
check("  ...and measured once `bore_dia_mm` says which", r.status == ic.PASS, r.measured)
K.cylinders["Shoulder.horn"] = [cyl("shaft", 5.9, point=(10, 10, 0)), cyl("shaft", 9.0, point=(10, 10, 0), area=300)]
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link", "bore_dia_mm": 6.1, "min_clearance_mm": 0.05})
check("a stepped shaft with no `shaft_dia_mm`: NOT MEASURED, asking which", r.status == ic.NOT_MEASURED and "shaft_dia_mm" in r.reason, r.reason)
K.cylinders["Shoulder.horn"] = []
r = go("fit", {"shaft": "Shoulder.horn", "bore": "Arm.link"})
check("a shaft body with no cylinder: NOT MEASURED", r.status == ic.NOT_MEASURED and "no cylindrical shaft" in r.reason, r.reason)
r = go("fit", {"shaft": "Base", "bore": "Arm.link"})
check("a part with two bodies as the shaft is ambiguous: NOT MEASURED", r.status == ic.NOT_MEASURED and "ONE body" in r.reason, r.reason)

section("integrate_checks: coaxial")
K.cylinders["Base.post"] = [cyl("shaft", 10, point=(30, 20, 10))]
K.cylinders["Arm.cap"] = [cyl("bore", 8, point=(30.02, 20.0, 40))]
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap", "tol_mm": 0.05})
check("axes 0.02 mm apart within 0.05: PASS with both numbers", r.status == ic.PASS and "0.0200 mm apart" in r.measured, r.measured)
K.cylinders["Arm.cap"] = [cyl("bore", 8, point=(30.3, 20.0, 40))]
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap", "tol_mm": 0.05})
check("axes 0.3 mm apart FAIL, naming how far over", r.status == ic.FAIL and "0.3000 mm apart" in r.measured and "0.2500 mm over" in r.measured, r.measured)
K.cylinders["Arm.cap"] = [cyl("bore", 8, axis=(0.0, 0.1, 1.0), point=(30, 20, 40))]
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap", "tol_deg": 0.5})
check("axes 5.7 degrees from parallel FAIL on the angle", r.status == ic.FAIL and "degrees over" in r.measured, r.measured)
K.cylinders["Arm.cap"] = [cyl("bore", 4, point=(0, 0, 0)), cyl("bore", 4, point=(20, 0, 0)), cyl("bore", 6, point=(20, 0, 0))]
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap"})
check("a body with holes on several axes and no way to say which: NOT MEASURED, saying how to choose",
      r.status == ic.NOT_MEASURED and "different axes" in r.reason and "`b_dia_mm` or `b_near`" in r.reason, r.reason)
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap", "b_near": [20, 0, 5]})
check("`b_near` picks the hole nearest a point, and a hole with a counterbore on one axis is one axis",
      r.status == ic.FAIL and "22.3607 mm apart" in r.measured, (r.status, r.measured, r.reason))
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap", "b_dia_mm": 6, "tol_mm": 25})
check("`b_dia_mm` picks by diameter", r.status == ic.PASS, r.measured)
K.cylinders["Arm.cap"] = []
r = go("coaxial", {"a": "Base.post", "b": "Arm.cap"})
check("a body with no cylinder: NOT MEASURED", r.status == ic.NOT_MEASURED and "no cylindrical face" in r.reason, r.reason)

section("integrate_checks: envelopes and the report")
env = {"min": [0.0, 0.0, 0.0], "max": [80.0, 60.0, 90.0]}
r = ic.check_envelope("shoulder", env, {"min": [1, 1, 0], "max": [70, 50, 90]})
check("a part inside its envelope passes", r.status == ic.PASS and "inside its envelope" in r.measured, r.measured)
r = ic.check_envelope("shoulder", env, {"min": [-2, 1, 0], "max": [85, 50, 90]})
check("a part outside it FAILS with how far, per side", r.status == ic.FAIL
      and "2.000 mm below x=0" in r.measured and "5.000 mm above x=80" in r.measured, r.measured)
check("an envelope's part is found by the assembly part's name (any case) or by the design placed",
      ic.envelope_owner("shoulder", {"Shoulder": ["a"]}, {}) == "Shoulder"
      and ic.envelope_owner("arm", {"Link": ["a"]}, {"Link": "parts/arm.py"}) == "Link"
      and ic.envelope_owner("parts/arm.py", {"Link": ["a"]}, {"Link": "parts/arm.py"}) == "Link"
      and ic.envelope_owner("ghost", {"Link": ["a"]}, {"Link": "parts/arm.py"}) is None)
pairs = [{"a": "Base", "b": "Arm", "verdict": "interfering", "gap_mm": 0.0, "overlap_mm3": 4.2, "joints": ["shoulder"]},
         {"a": "Base", "b": "Stop", "verdict": "clear", "gap_mm": 3.5, "overlap_mm3": 0.0, "joints": []},
         {"a": "Arm", "b": "Stop", "verdict": "far", "gap_mm": None, "at_least_mm": 60.0, "overlap_mm3": 0.0, "joints": []},
         {"a": "A", "b": "B", "verdict": "touching", "gap_mm": 0.0, "overlap_mm3": 0.0, "joints": []}]
lines = ic.pair_lines(pairs)
check("a pair table says interfering, clear, far (with the box bound, never a gap it did not measure) and touching",
      "INTERFERING, 4.2 mm3 shared [joint shoulder]" in lines[0] and "clear, gap 3.5 mm" in lines[1]
      and "far (at least 60 mm apart by their boxes)" in lines[2] and "touching, no gap" in lines[3], lines)
results = [ic.Result("a", "gap", ic.PASS), ic.Result("b", "fit", ic.FAIL), ic.Result("c", "x", ic.NOT_MEASURED, reason="why")]
check("the summary counts every status and the interfering pairs",
      ic.summary_line(results, pairs) == "4 part pairs (1 interfering); 3 checks: 1 pass, 1 FAIL, 1 NOT MEASURED")
check("a NOT MEASURED line carries its reason, a PASS line its number",
      "why" in results[2].line() and results[2].line().startswith("NOT MEASURED"))

raise SystemExit(report(min_checks=100))
