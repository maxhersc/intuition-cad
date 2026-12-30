"""The electrical record, `electrical.json` (no kernel; ENGINEERING_MCP.md steps 7).

`electrical.py` keeps a RECORD TO CHECK: components with sourced ratings, pins and a
seat, nets, power rails with their loads, and a harness. The checks are sums, one
distance and one list. Here, with no kernel:

  * the tool edits the file (add, connect, set, remove) and the harness INFORMS: an
    unknown pin, a net with one pin, a rating with no source are kept and named; only a
    change that cannot be made (an id that exists, a path through nothing) says so and
    changes nothing; a file that is not JSON is never overwritten; keys the person wrote
    by hand survive a change;
  * SIX PROCESSES racing writes lose none (and the same race with the lock turned off
    does lose some, which is what proves the lock is the reason);
  * `power` by hand-worked numbers: a rail with margin, one that is over, every
    INCOMPLETE case (a load with no current, a supply with no rating, no voltage), where
    a bound that already breaks the limit says OVER; a guess or a bare number is USED,
    OK or OVER on the numbers, and named in a note (SOURCES_INFORM.md); a battery's run
    time worked by hand;
  * `harness`: the straight-line length of a wire from the pins' places (a turn of 90
    degrees worked by hand), labelled a lower bound, a stated route shorter than it is
    IMPOSSIBLE, the ampacity compared only when the person gave one, connector mates,
    NOT MEASURED for what cannot be placed;
  * the seated check against a scripted scene, and the bill-of-materials lines.
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import bom
import electrical as el
import integrate_checks as ic
import portable

TMP = Path(tempfile.mkdtemp(prefix="athena-electrical-"))


def project(name):
    folder = TMP / name
    (folder / "parts").mkdir(parents=True)
    return folder


def Q(value, source="datasheet", ref=""):
    return {"value": value, "source": source, **({"ref": ref} if ref else {})}


def raw(folder):
    return json.loads((folder / "electrical.json").read_text())


# ── the tool ────────────────────────────────────────────────────────────────

section("an empty project has no electrical file, and says how to start")
P = project("a")
text, bad = el.run(P, {"action": "show"})
check("show says nothing is recorded and writes no file",
      not bad and "Nothing is recorded yet" in text and not (P / "electrical.json").exists(), text)
check("the project's summary of it is nothing", el.summary(P) == [])
text, bad = el.run(P, {"action": "nonsense"})
check("an unknown action lists the actions", bad and "show, add, connect, set, remove" in text, text)

section("add: components, kept with what is open")
text, bad = el.run(P, {"action": "add", "what": "component", "id": "psu", "data": {
    "kind": "battery", "ratings": {"capacity_mah": Q(2000, "datasheet", "p.1")},
    "pins": {"OUT": {"role": "power_out", "at": [0, 0, 0]}, "GND": {"role": "ground"}},
    "seat": {"body": "Base.plate", "at": [10, 0, 5]}}})
check("a component is added and the file is plain JSON a client can read",
      not bad and text.startswith("Added component psu") and raw(P)["components"]["psu"]["kind"] == "battery"
      and raw(P)["format"] == 1, text)
text, bad = el.run(P, {"action": "add", "what": "component", "id": "ctrl", "data": {
    "kind": "board", "part": "rpi-4-b", "ratings": {"supply_v": 5},
    "pins": {"5V": {"role": "power_in", "at": [3, 4, 0]}, "GND": {}}}})
check("a bare number rating is kept and named as having no source",
      not bad and "rating supply_v has no source named" in text, text)
text, bad = el.run(P, {"action": "add", "what": "component", "id": "x", "data": {"kind": "gizmo"}})
check("an unknown kind is kept and named, never refused", not bad and "kind 'gizmo' is none of" in text, text)
text, bad = el.run(P, {"action": "add", "what": "component", "id": "x", "data": {"kind": "led"}})
check("an id that exists is the one thing refused, and nothing changes",
      bad and "already exists" in text and raw(P)["components"]["x"]["kind"] == "gizmo", text)
text, bad = el.run(P, {"action": "add", "what": "component", "id": "bad id", "data": {}})
check("an id that cannot be the front of `id.pin` is said", bad and "letters, digits" in text, text)
text, bad = el.run(P, {"action": "add", "what": "component", "id": "y", "data": "not an object"})
check("data that is not an object is said", bad and "needs `data`" in text, text)
el.run(P, {"action": "remove", "what": "component", "id": "x"})

section("connect: a net, its pins, and what is open about it")
text, bad = el.run(P, {"action": "connect", "net": "GND", "pins": ["ctrl.GND", "psu.GND"]})
check("a net joins pins", not bad and "Net GND now joins ctrl.GND, psu.GND" in text
      and raw(P)["nets"]["GND"] == ["ctrl.GND", "psu.GND"], text)
text, bad = el.run(P, {"action": "connect", "net": "SIG", "pins": "ctrl.GPIO4"})
check("a net with one pin, and a pin the component does not declare, are kept and named",
      not bad and "net SIG has 1 pin" in text and "has no pin `GPIO4`" in text, text)
text, bad = el.run(P, {"action": "connect", "net": "OTHER", "pins": ["ctrl.GND", "psu.OUT"]})
check("a pin on two nets is named", "pin ctrl.GND is on two nets" in text, text)
text, bad = el.run(P, {"action": "connect", "net": "GND", "pins": ["ctrl.GND", "psu.OUT"]})
check("connecting a pin already there adds only the new one", "added psu.OUT" in text
      and raw(P)["nets"]["GND"] == ["ctrl.GND", "psu.GND", "psu.OUT"], text)
text, bad = el.run(P, {"action": "connect", "net": "N"})
check("connect without pins says what it needs", bad and "needs `net`" in text, text)
el.run(P, {"action": "remove", "what": "net", "id": "OTHER"})
el.run(P, {"action": "remove", "what": "pin", "id": "GND", "pin": "psu.OUT"})
check("a pin is taken off a net", "psu.OUT" not in raw(P)["nets"]["GND"])

section("rails, loads, wires, mates")
text, bad = el.run(P, {"action": "add", "what": "rail", "id": "5v", "data": {
    "voltage": Q(5), "supply": {"pin": "psu.OUT", "max_current": Q(3)},
    "loads": [{"pin": "ctrl.5V", "typ": Q(0.6), "max": Q(1.2), "duty": Q(0.5, "brief")}]}})
check("a rail is added", not bad and text == "Added rail 5v.", text)
text, bad = el.run(P, {"action": "add", "what": "load", "id": "5v", "data": {
    "pin": "ctrl.GND", "typ": 0.1}})
check("a load is added to a rail, and its numbers with no source are named",
      not bad and "load ctrl.GND typ has no source named" in text and "states no max current" in text
      and len(raw(P)["rails"]["5v"]["loads"]) == 2, text)
el.run(P, {"action": "remove", "what": "load", "id": "5v", "pin": "ctrl.GND"})
check("a load is removed by its pin", len(raw(P)["rails"]["5v"]["loads"]) == 1)
text, bad = el.run(P, {"action": "add", "what": "load", "id": "nope", "data": {"pin": "a.b"}})
check("a load for a rail that does not exist is said", bad and "no rail 'nope'" in text, text)
text, bad = el.run(P, {"action": "add", "what": "wire", "id": "w1", "data": {
    "from": "psu.OUT", "to": "ctrl.5V", "gauge": {"mm2": 0.5}, "colour": "red"}})
check("a wire is added under harness.wires", not bad and raw(P)["harness"]["wires"]["w1"]["colour"] == "red", text)
text, bad = el.run(P, {"action": "add", "what": "wire", "id": "w2", "data": {"from": "psu.OUT", "to": "ghost.X"}})
check("a wire to a component that does not exist is kept and named", not bad and "names no component" in text, text)
text, bad = el.run(P, {"action": "add", "what": "mate", "id": "m1", "data": {"a": "ctrl", "b": "nobody"}})
check("a mate of a non-connector and of nothing is kept and named",
      not bad and "no component here" in text, text)

section("set: any field by path; null clears; a path through nothing changes nothing")
text, bad = el.run(P, {"action": "set", "path": "components.ctrl.ratings.supply_v", "value": Q(5, "datasheet", "p.2")})
check("a rating is set with its source and the open problem goes", not bad and "no source" not in text
      and raw(P)["components"]["ctrl"]["ratings"]["supply_v"]["source"] == "datasheet", text)
before = (P / "electrical.json").read_text()
text, bad = el.run(P, {"action": "set", "path": "components.ghost.ratings.x", "value": 1})
check("a path through a component that is not there is refused and nothing is written",
      bad and "`add` it first" in text and (P / "electrical.json").read_text() == before, text)
text, bad = el.run(P, {"action": "set", "path": "ratings.x", "value": 1})
check("a path that is too short says what a path looks like", bad and "needs `path`" in text, text)
text, bad = el.run(P, {"action": "set", "path": "wires.w1.colour", "value": 1})
check("a path outside the record is said", bad and "not part of the record" in text, text)
text, bad = el.run(P, {"action": "set", "path": "components.ctrl.ratings.supply_v", "value": None})
check("null clears a field", not bad and text.startswith("Cleared")
      and "supply_v" not in raw(P)["components"]["ctrl"]["ratings"], text)
text, bad = el.run(P, {"action": "set", "path": ["components", "ctrl", "pins", "GPIO.2"], "value": {"role": "signal"}})
check("a path given as a list can name a pin with a dot in it",
      not bad and "GPIO.2" in raw(P)["components"]["ctrl"]["pins"], text)
text, bad = el.run(P, {"action": "set", "path": "rails.5v.loads.0.max", "value": Q(1.5)})
check("a list index is a path part", not bad and raw(P)["rails"]["5v"]["loads"][0]["max"]["value"] == 1.5, text)
text, bad = el.run(P, {"action": "remove", "what": "component", "id": "psu"})
check("removing a component says what still names it and leaves those entries alone",
      not bad and "Removed component psu" in text and "kept and flagged" in text
      and "psu.OUT" in json.dumps(raw(P)["harness"]), text)
text, bad = el.run(P, {"action": "remove", "what": "component", "id": "psu"})
check("removing what is not there changes nothing", bad and "there is no component 'psu'" in text, text)

section("a file the person edited by hand: its own keys survive, a broken one is never overwritten")
P2 = project("hand")
(P2 / "electrical.json").write_text(json.dumps({
    "note": "my own key", "components": {"a": {"kind": "board", "colour_of_pcb": "green",
                                                "pins": {"1": {}}}}}))
text, bad = el.run(P2, {"action": "add", "what": "component", "id": "b", "data": {"kind": "led"}})
data = raw(P2)
check("a hand-written key at the top and inside a component are both kept",
      data["note"] == "my own key" and data["components"]["a"]["colour_of_pcb"] == "green"
      and "b" in data["components"], data)
check("the unknown field is named as not read", "unknown field `colour_of_pcb`" in el.view(P2)[0])
P3 = project("broken")
(P3 / "electrical.json").write_text("{ this is not json")
for action, args in (("add", {"what": "component", "id": "z", "data": {"kind": "led"}}),
                     ("connect", {"net": "N", "pins": ["a.b", "c.d"]}),
                     ("set", {"path": "components.z.kind", "value": "led"}),
                     ("remove", {"what": "component", "id": "z"})):
    text, bad = el.run(P3, {"action": action, **args})
    check(f"{action} on a file that is not JSON says so and does not overwrite it",
          bad and "is not valid JSON" in text and (P3 / "electrical.json").read_text() == "{ this is not json", text)
text, bad = el.view(P3)
check("show says where the file is broken", bad and "not valid JSON" in text, text)
P4 = project("shape")
(P4 / "electrical.json").write_text(json.dumps({"components": ["not", "an", "object"], "rails": 5}))
text, bad = el.view(P4)
check("a section of the wrong shape is named and the rest still reads (never raises)",
      not bad and "`components` must be an object" in text and "`rails` must be an object" in text, text)
text, bad = el.run(P4, {"action": "add", "what": "component", "id": "q", "data": {"kind": "led"}})
check("an edit that would go into the wrong-shaped section is refused, in words",
      bad and "is not an object keyed by id" in text, text)
check("normalize never raises on junk", all(isinstance(el.normalize(x), el.Record)
                                            for x in (None, 5, [], "x", {"components": {"a": 5}},
                                                      {"rails": {"r": {"loads": 7}}},
                                                      {"harness": {"wires": {"w": {"gauge": 3}}}},
                                                      {"nets": {"n": "x"}})))

# ── several processes ───────────────────────────────────────────────────────

section("several PROCESSES writing at once lose nothing")
WORKERS, EACH = 6, 8
CHILD = f"""
import sys, os, time
sys.path.insert(0, {str(ROOT)!r})
import electrical as el
import project_contract as pc
from pathlib import Path
project, me, go = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
if os.environ.get("RACE_NO_LOCK") == "1":
    import contextlib
    pc.locked = lambda *a, **k: contextlib.nullcontext()
while not go.exists():
    time.sleep(0.001)
refused = []
for i in range({EACH}):
    for change in (
            {{"action": "add", "what": "component", "id": f"{{me}}-{{i}}",
              "data": {{"kind": "led", "pins": {{"A": {{}}, "K": {{}}}}}}}},
            {{"action": "connect", "net": f"{{me}}-{{i}}-net", "pins": [f"{{me}}-{{i}}.A", f"{{me}}-{{i}}.K"]}}):
        text, bad = el.run(project, change)
        refused += [text] if bad else []
if refused:
    sys.exit("refused: " + "; ".join(refused))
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


RACE = project("race")
started = time.monotonic()
codes, outs = race(RACE)
final = raw(RACE)
check("every process finished cleanly, none of its changes refused", codes == [0] * WORKERS, [o[1][-300:] for o in outs if o[1]])
check(f"all {WORKERS * EACH} components and all {WORKERS * EACH} nets are in the file",
      len(final["components"]) == WORKERS * EACH and len(final["nets"]) == WORKERS * EACH,
      (len(final["components"]), len(final["nets"])))
check("the file reads back with no problem", el.load(RACE, library=False)[0].problems == [],
      el.load(RACE, library=False)[0].problems[:3])
print(f"      {WORKERS} processes x {EACH} rounds of add + connect: {time.monotonic() - started:.2f} s, none lost")
check("the lock file is under build/ (gitignored) and is its own, not the contract's",
      (RACE / "build" / "electrical.lock").exists() and not (RACE / "build" / "interfaces.lock").exists())
HELD = project("held")
free, real_library = [], el._library


def library_with_the_lock_tried(folder):
    with open(HELD / "build" / "electrical.lock", "a+") as handle:
        free.append(portable.try_lock(handle))
        if free[-1]:
            portable.unlock(handle)
    return real_library(folder)


el._library = library_with_the_lock_tried
try:
    el.run(HELD, {"action": "add", "what": "component", "id": "c", "data": {"kind": "led", "pins": {"A": {}}}})
    el.run(HELD, {"action": "connect", "net": "n", "pins": ["c.A"]})
    el.run(HELD, {"action": "set", "path": "components.c.kind", "value": "lamp"})
finally:
    el._library = real_library
check("the parts library is loaded with the lock let go, whatever the change (loading it under the "
      "lock kept six writers waiting past the 30 s on Windows)", free == [True] * 3, free)
RACE2 = project("race-nolock")
codes2, _ = race(RACE2, no_lock=True)
lost = WORKERS * EACH - len(raw(RACE2).get("components", {}))
check("the same race with the lock turned off DOES lose edits (so the lock is what prevents it)",
      lost > 0 or codes2 != [0] * WORKERS, f"lost {lost}")

# ── power ───────────────────────────────────────────────────────────────────

section("power: sums worked by hand")


def rec_of(rails, components=None):
    comps = components or {}
    for rail in rails.values():
        pin = (rail.get("supply") or {}).get("pin", "")
        comp = pin.split(".")[0]
        if comp and comp not in comps:
            comps[comp] = {"kind": "regulator", "pins": {pin.split(".", 1)[1]: {}}}
        for ld in rail.get("loads", []):
            c = ld["pin"].split(".")[0]
            if c not in comps:
                comps[c] = {"kind": "board", "pins": {ld["pin"].split(".", 1)[1]: {}}}
            else:
                comps[c].setdefault("pins", {})[ld["pin"].split(".", 1)[1]] = {}
    return el.normalize({"components": comps, "rails": rails})


# rail 5v: 5 V, supply 3.0 A. servo typ 0.2 A duty 0.5 max 1.0 A; board typ 0.6 A max 1.2 A.
# peak = 1.0 + 1.2 = 2.2 A; average = 0.2 * 0.5 + 0.6 = 0.7 A; margin 0.8 A; 11.0 W peak, 3.5 W average.
ok = rec_of({"5v": {"voltage": Q(5), "supply": {"pin": "reg.OUT", "max_current": Q(3.0)},
                    "loads": [{"pin": "servo.V", "typ": Q(0.2), "max": Q(1.0), "duty": Q(0.5, "brief")},
                              {"pin": "board.V", "typ": Q(0.6), "max": Q(1.2)}]}})
r = el.power_report(ok).rails[0]
check("a rail with margin: OK, peak 2.2 A, average 0.7 A, margin 0.8 A",
      r.status == el.OK and math.isclose(r.max_a, 2.2) and math.isclose(r.typ_a, 0.7)
      and math.isclose(r.margin_a, 0.8) and not r.gaps, (r.status, r.max_a, r.typ_a, r.margin_a, r.gaps))
check("  ...and its watts: 5 V x 2.2 A = 11 W peak, 5 V x 0.7 A = 3.5 W average",
      math.isclose(r.power_max_w, 11.0) and math.isclose(r.power_typ_w, 3.5))
text = el.power_text(ok)
check("the answer says where each number came from", "supply max current: 3 A (datasheet)" in text
      and "duty 0.5" in text and "margin at peak +0.800 A (under the supply)" in text, text)

over = rec_of({"3v3": {"voltage": Q(3.3), "supply": {"pin": "reg.OUT", "max_current": Q(2.0)},
                       "loads": [{"pin": "a.V", "typ": Q(1.0), "max": Q(1.5)},
                                 {"pin": "b.V", "typ": Q(0.5), "max": Q(1.0)}]}})
r = el.power_report(over).rails[0]
check("a rail that is over: OVER by 0.5 A (2.5 A of peak against 2.0 A)",
      r.status == el.OVER and math.isclose(r.margin_a, -0.5), (r.status, r.margin_a))
check("  ...and the answer says OVER with the negative margin",
      "OVER" in el.power_text(over) and "-0.500 A" in el.power_text(over))

section("power: instrument honesty (a missing number is INCOMPLETE; a guess is used and named)")
base = {"voltage": Q(5), "supply": {"pin": "reg.OUT", "max_current": Q(3.0)}}


def status(**changes):
    rail = {**base, "loads": [{"pin": "a.V", "typ": Q(0.5), "max": Q(1.0)}], **changes}
    return el.power_report(rec_of({"r": rail})).rails[0]


r = status(loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.0, "guess")}])
check("a guess among the loads: OK on the numbers, and a note names the caller's estimate",
      r.status == el.OK and not r.gaps
      and any("maximum current 1: its source is a guess, used as stated" in n for n in r.notes), (r.status, r.notes))
r = status(loads=[{"pin": "a.V", "typ": Q(0.5), "max": 1.0}])
check("a bare number with no source: OK, its missing source named", r.status == el.OK
      and any("no source named" in n for n in r.notes), (r.status, r.notes))
r = status(loads=[{"pin": "a.V", "typ": Q(0.5)}])
check("a load with no maximum current: INCOMPLETE naming it",
      r.status == el.INCOMPLETE and any("load a.V has no maximum current" in g for g in r.gaps), r.gaps)
r = status(loads=[{"pin": "a.V", "max": Q(1.0)}])
check("a load with no typical current: INCOMPLETE", r.status == el.INCOMPLETE
      and any("no typical current" in g for g in r.gaps), r.gaps)
r = status(supply={"pin": "reg.OUT"})
check("a supply with no rating: INCOMPLETE, and no margin is given",
      r.status == el.INCOMPLETE and r.margin_a is None and any("states no max current" in g for g in r.gaps), r.gaps)
r = status(supply={"pin": "reg.OUT", "max_current": Q(3.0, "guess")})
check("a supply rating that is a guess: OK on the numbers, the guess named",
      r.status == el.OK and any("supply reg.OUT max current 3: its source is a guess" in n for n in r.notes),
      (r.status, r.notes))
r = status(voltage=None)
check("a rail with no voltage: INCOMPLETE, and no watts", r.status == el.INCOMPLETE and r.power_max_w is None
      and any("no voltage" in g for g in r.gaps), r.gaps)
r = status(loads=[])
check("a rail with no loads: INCOMPLETE", r.status == el.INCOMPLETE and any("no loads" in g for g in r.gaps), r.gaps)
r = status(loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.0), "duty": Q(1.5, "brief")}])
check("a duty over 1 (a percentage) is INCOMPLETE and said", r.status == el.INCOMPLETE
      and any("not a fraction" in g for g in r.gaps), r.gaps)
r = el.power_report(el.normalize({"rails": {"r": {
    "voltage": Q(5), "supply": {"pin": "ghost.OUT", "max_current": Q(3.0)},
    "loads": [{"pin": "a.V", "typ": Q(0.5), "max": Q(1.0)}]}}})).rails[0]
check("a supply component that is not in the record is INCOMPLETE, and says so",
      r.status == el.INCOMPLETE and any("not in the record" in g for g in r.gaps), r.gaps)
# a bound that already breaks the limit says OVER, whatever the sources of its numbers
r = status(supply={"pin": "reg.OUT", "max_current": Q(1.0)},
           loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.5)}, {"pin": "b.V", "typ": Q(0.1)}])
check("the stated loads alone already exceed the supply, though one load has a gap: OVER, and says why",
      r.status == el.OVER and any("stated numbers alone" in n for n in r.notes), (r.status, r.notes))
r = status(supply={"pin": "reg.OUT", "max_current": Q(1.0)},
           loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.5, "guess")}])
check("a load that is a guess over the limit is OVER on the numbers, the guess named",
      r.status == el.OVER and any("its source is a guess" in n for n in r.notes), (r.status, r.max_a))
r = status(supply={"pin": "reg.OUT", "max_current": Q(1.0, "guess")},
           loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.5)}])
check("a sourced load over a GUESSED supply is OVER on the numbers", r.status == el.OVER, r.status)
r = status(loads=[{"pin": "a.V", "typ": Q(0.5), "max": Q(1.0)}])
check("a load that states no duty is taken as on all the time and the answer says so",
      r.status == el.OK and any("states no duty: taken as 1" in n for n in r.notes), r.notes)

section("power: a regulator's input current is carried back to the rail that feeds it")


def chain(topology="linear", ratings=None, in_load=None, down_loads=None, up_v=12):
    """A 12 V rail from a battery feeds `reg` (its IN pin is a load); `reg` supplies the 5 V rail."""
    reg = {"kind": "regulator", "ratings": ratings or {}, "pins": {"IN": {}, "OUT": {}}}
    if topology:
        reg["topology"] = topology
    return el.normalize({
        "components": {"batt": {"kind": "battery", "pins": {"OUT": {}}}, "reg": reg,
                       "servo": {"kind": "servo", "pins": {"V": {}}},
                       "board": {"kind": "board", "pins": {"V": {}}},
                       "fan": {"kind": "other", "pins": {"V": {}}}},
        "rails": {
            "vbat": {"voltage": Q(up_v), "supply": {"pin": "batt.OUT", "max_current": Q(5.0)},
                     "loads": [{"pin": "reg.IN", **(in_load or {})},
                               {"pin": "fan.V", "typ": Q(0.1), "max": Q(0.2)}]},
            "5v": {"voltage": Q(5), "supply": {"pin": "reg.OUT", "max_current": Q(3.0)},
                   "loads": down_loads or [{"pin": "servo.V", "typ": Q(0.4), "max": Q(1.0)},
                                           {"pin": "board.V", "typ": Q(0.2), "max": Q(0.5)}]}}})


def up(rec):
    return next(r for r in el.power_report(rec).rails if r.id == "vbat")


# downstream: typ 0.4 + 0.2 = 0.6 A, peak 1.0 + 0.5 = 1.5 A.
r = up(chain("linear"))
check("a LINEAR regulator: the upstream rail carries the output current (peak 1.5 + fan 0.2 = 1.7 A, "
      "average 0.6 + 0.1 = 0.7 A), and is OK",
      r.status == el.OK and math.isclose(r.max_a, 1.7) and math.isclose(r.typ_a, 0.7) and not r.gaps,
      (r.status, r.max_a, r.typ_a, r.gaps))
check("  ...the load is marked derived, and the notes say linear input = output",
      any(l.get("derived_from") == "reg" for l in r.loads) and any("linear" in n for n in r.notes), r.notes)
check("  ...and the text says DERIVED, with its numbers",
      "DERIVED from regulator reg" in el.power_text(chain("linear")) and "typ 0.6 A, max 1.5 A"
      in el.power_text(chain("linear")), el.power_text(chain("linear")))
r = up(chain("linear", {"quiescent_a": Q(0.005, "datasheet")}))
check("a sourced quiescent current is added to both: 1.505 + 0.2 = 1.705 A peak",
      r.status == el.OK and math.isclose(r.max_a, 1.705) and math.isclose(r.typ_a, 0.705), (r.status, r.max_a))
r = up(chain("linear", {"quiescent_a": Q(0.005, "guess")}))
check("a guessed quiescent current is added (1.705 A), OK, and named as the caller's estimate",
      r.status == el.OK and math.isclose(r.max_a, 1.705) and any("quiescent_a" in n and "guess" in n for n in r.notes),
      (r.status, r.notes))
# switching, 0.9 efficient, 12 V in: typ 5 V x 0.6 A = 3.0 W -> 3 / (0.9 x 12) = 0.27778 A;
# peak 5 x 1.5 = 7.5 W -> 0.69444 A; with the fan 0.89444 A peak, 0.37778 A average.
r = up(chain("switching", {"efficiency": Q(0.9, "datasheet")}))
check("a SWITCHING regulator with a sourced efficiency: input = output power / (0.9 x 12 V)",
      r.status == el.OK and math.isclose(r.max_a, 0.2 + 7.5 / 10.8, rel_tol=1e-9)
      and math.isclose(r.typ_a, 0.1 + 3.0 / 10.8, rel_tol=1e-9), (r.status, r.max_a, r.typ_a, r.gaps))
r = up(chain("switching"))
check("a switching regulator with NO efficiency is INCOMPLETE, naming the missing efficiency",
      r.status == el.INCOMPLETE and any("efficiency" in g for g in r.gaps), (r.status, r.gaps))
r = up(chain("switching", {"efficiency": Q(0.9, "guess")}))
check("a guessed efficiency is used: OK on the computed value, the guess named",
      r.status == el.OK and math.isclose(r.max_a, 0.2 + 7.5 / 10.8, rel_tol=1e-9)
      and any("efficiency" in n and "guess" in n for n in r.notes), (r.status, r.max_a, r.notes))
r = up(chain(""))
check("a regulator that states no topology is INCOMPLETE and says to state it, nothing is assumed",
      r.status == el.INCOMPLETE and any("topology" in g for g in r.gaps), (r.status, r.gaps))
r = up(chain("linear", down_loads=[{"pin": "servo.V", "typ": Q(0.4), "max": Q(1.0, "guess")}]))
check("a guessed load downstream is carried up: the upstream rail is OK on the numbers, no gap",
      r.status == el.OK and not r.gaps and math.isclose(r.max_a, 0.2 + 1.0), (r.status, r.gaps, r.max_a))
r = up(chain("linear", in_load={"typ": Q(1.0), "max": Q(2.0)}))
check("a stated input current on the regulator's pin stands: nothing is derived over it",
      r.status == el.OK and math.isclose(r.max_a, 2.2) and not any(l.get("derived_from") for l in r.loads),
      (r.status, r.max_a))
check("the regulator topology is validated: an unknown one is a problem, kept",
      any("topology" in p for p in el.normalize({"components": {"x": {"kind": "regulator",
                                                                       "topology": "magic"}}}).problems))
bat = el.power_report(chain("linear")).batteries[0]
check("the battery's average draw includes what the regulator draws (0.7 A)",
      math.isclose(bat.avg_a, 0.7) and math.isclose(bat.max_a, 1.7), (bat.avg_a, bat.max_a))

section("a battery's run time, by hand")
bat = el.normalize({
    "components": {"cell": {"kind": "battery", "ratings": {"capacity_mah": Q(2000)}, "pins": {"P": {}}},
                   "mcu": {"kind": "board", "pins": {"V": {}}},
                   "servo": {"kind": "servo", "pins": {"V": {}}}},
    "rails": {"vbat": {"voltage": Q(7.4), "supply": {"pin": "cell.P", "max_current": Q(10)},
                       "loads": [{"pin": "mcu.V", "typ": Q(0.1), "max": Q(0.3)},
                                 {"pin": "servo.V", "typ": Q(0.5), "max": Q(2.0), "duty": Q(0.4, "brief")}]}}})
b = el.power_report(bat).batteries[0]
# average = 0.1 + 0.5 * 0.4 = 0.3 A; 2000 mAh / 300 mA = 6.667 h; peak = 2.3 A; floor 2000/2300 = 0.8696 h
check("2000 mAh at an average of 0.3 A runs 6.667 h; with every load at its maximum, at least 0.870 h",
      b.status == el.OK and math.isclose(b.avg_a, 0.3) and math.isclose(b.run_h, 2000 / 300)
      and math.isclose(b.floor_h, 2000 / 2300), (b.status, b.avg_a, b.run_h, b.floor_h))
check("  ...and the text says it is the rated capacity, not derated", "not derated" in el.power_text(bat))
b2 = el.power_report(el.normalize({
    "components": {"cell": {"kind": "battery", "ratings": {"capacity_mah": Q(2000, "guess")}, "pins": {"P": {}}},
                   "mcu": {"kind": "board", "pins": {"V": {}}}},
    "rails": {"v": {"voltage": Q(5), "supply": {"pin": "cell.P", "max_current": Q(1)},
                    "loads": [{"pin": "mcu.V", "typ": Q(0.1), "max": Q(0.3)}]}}})).batteries[0]
check("a guessed capacity: the run time is a result (OK), the guess named in a note",
      b2.status == el.OK and b2.run_h is not None and "NOT a result" not in b2.line()
      and any("capacity_mah" in n and "guess" in n for n in b2.notes), (b2.line(), b2.notes))
b3 = el.power_report(el.normalize({
    "components": {"cell": {"kind": "battery", "pins": {"P": {}}}, "mcu": {"kind": "board", "pins": {"V": {}}}},
    "rails": {"v": {"voltage": Q(5), "supply": {"pin": "cell.P", "max_current": Q(1)},
                    "loads": [{"pin": "mcu.V", "typ": Q(0.1), "max": Q(0.3)}]}}})).batteries[0]
check("a battery with no capacity rating: no run time, INCOMPLETE, says what to add",
      b3.status == el.INCOMPLETE and b3.run_h is None and "capacity_mah" in b3.gaps[0], b3.gaps)
check("no rails at all says how to add one", "No rails are recorded" in el.power_text(el.Record()))

# ── harness ─────────────────────────────────────────────────────────────────

section("harness: straight-line length, a lower bound")
H = el.normalize({
    "components": {
        "a": {"kind": "board", "seat": {"body": "Base.plate", "at": [10, 0, 5]},
              "pins": {"P": {"at": [0, 0, 0]}, "Q": {"at": [3, 4, 0]}}},
        "b": {"kind": "board", "seat": {"body": "Base.plate", "at": [20, 0, 5], "rotate_deg": [0, 0, 90]},
              "pins": {"P": {"at": [3, 4, 0]}}},
        "c": {"kind": "board", "pins": {"P": {"at": [0, 0, 0]}}},
        "d": {"kind": "board", "seat": {"body": "Elsewhere", "at": [0, 0, 0]}, "pins": {"P": {"at": [0, 0, 0]}}},
        "e": {"kind": "board", "seat": {"body": "Base.plate", "at": [0, 0, 0]}, "pins": {"P": {}}}},
    "harness": {"wires": {
        "straight": {"from": "a.P", "to": "a.Q", "gauge": {"awg": 22}},
        "turned": {"from": "a.P", "to": "b.P", "gauge": {"mm2": 0.5}, "route_mm": 5},
        "longer": {"from": "a.P", "to": "b.P", "route_mm": 20},
        "unseated": {"from": "a.P", "to": "c.P"},
        "wrongbody": {"from": "a.P", "to": "d.P"},
        "nopin": {"from": "a.P", "to": "e.P"}}}})
text = el.harness_text(H, {"Base.plate", "Base"}, "assemblies/arm.py")
lines = {w: next(ln for ln in text.splitlines() if ln.startswith(f"Wire {w} ")) for w in H.wires}
# a.P at (10,0,5), a.Q at (13,4,5): 5.000 mm. b.P: R_z(90)(3,4,0) = (-4,3,0) + (20,0,5) = (16,3,5): from (10,0,5): sqrt(36+9)=6.708
check("a wire between two pins of one component: the 3-4-5 triangle, 5.00 mm",
      "at least 5.00 mm (straight line)" in lines["straight"], lines["straight"])
check("a wire to a component turned 90 degrees about Z: (3,4,0) becomes (-4,3,0), so 6.71 mm",
      "at least 6.71 mm (straight line)" in lines["turned"], lines["turned"])
check("the text calls it a lower bound", "LOWER BOUND" in text and "a real route goes around things" in text)
check("a stated route SHORTER than the straight line is IMPOSSIBLE, by 1.71 mm",
      "IMPOSSIBLE, 1.71 mm shorter" in lines["turned"], lines["turned"])
check("a stated route longer than the straight line is shown and not flagged",
      "stated route 20 mm" in lines["longer"] and "IMPOSSIBLE" not in lines["longer"], lines["longer"])
check("a component with no seat: NOT MEASURED, saying to give `seat.at`",
      "NOT MEASURED" in lines["unseated"] and "no `seat.at`" in lines["unseated"], lines["unseated"])
check("a seat on a body the assembly does not have: NOT MEASURED naming it",
      "NOT MEASURED" in lines["wrongbody"] and "'Elsewhere'" in lines["wrongbody"], lines["wrongbody"])
check("a pin with no position: NOT MEASURED", "NOT MEASURED" in lines["nopin"] and "no `at`" in lines["nopin"], lines["nopin"])
check("the summary counts what was and was not measured",
      "3 wire(s) measured, 3 NOT MEASURED, 1 with an impossible stated route" in text, text.splitlines()[-1])
text2 = el.harness_text(H)
check("with no assembly named it says seats are NOT checked against a body, and the wire to the "
      "'wrong' body is then measured from the stated positions (sqrt(10^2 + 5^2) = 11.18 mm)",
      "NOT checked against any built body" in text2
      and "at least 11.18 mm" in next(ln for ln in text2.splitlines() if ln.startswith("Wire wrongbody ")), text2)
check("rotation by hand: X then Y then Z, a quarter turn about Z maps x to y",
      all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(
          [sum(m * v for m, v in zip(row, (1, 0, 0))) for row in el.rotation([0, 0, 90])], (0, 1, 0))))

section("harness: gauge against current only when an ampacity was given")


def wire_text(ampacity=None, rail_extra=None, supply=3.0):
    rec = el.normalize({
        "components": {"psu": {"kind": "regulator", "seat": {"body": "B", "at": [0, 0, 0]}, "pins": {"OUT": {"at": [0, 0, 0]}}},
                       "mcu": {"kind": "board", "seat": {"body": "B", "at": [100, 0, 0]}, "pins": {"V": {"at": [0, 0, 0]}}}},
        "rails": {"5v": {"voltage": Q(5), "supply": {"pin": "psu.OUT", "max_current": Q(supply)},
                         "loads": [{"pin": "mcu.V", "typ": Q(0.5), "max": Q(1.2), **(rail_extra or {})}]}},
        "harness": {"wires": {"w": {"from": "psu.OUT", "to": "mcu.V", "gauge": {"mm2": 0.5},
                                    **({"ampacity_a": ampacity} if ampacity is not None else {})}}}})
    return el.harness_text(rec, {"B"}, "x.py")


t = wire_text()
check("no ampacity given: it says so, compares nothing, and shows the current it would carry",
      "no ampacity given" in t and "no ampacity table" in t and "up to 1.2 A (rail 5v peak load)" in t, t)
t = wire_text(Q(3.0))
check("an ampacity with a source above the current: OK with the margin 1.8 A",
      "OK, margin +1.800 A" in t, t)
t = wire_text(Q(1.0))
check("an ampacity below the current: OVER", "against 1.2 A (rail 5v peak load): OVER" in t, t)
t = wire_text(Q(3.0, "guess"))
check("an ampacity that is a guess: OK on the numbers, the guess named", "OK, margin +1.800 A" in t
      and "used as stated, the caller's own estimate" in t and "INCOMPLETE" not in t, t)
t = wire_text(Q(3.0), rail_extra={"max": Q(1.2, "guess")})
check("a current with a guess in it: the wire is OK on the numbers", "OK, margin +1.800 A" in t
      and "INCOMPLETE" not in t, t)
t = wire_text(Q(1.0), rail_extra={"max": Q(1.2, "guess")})
check("a guessed current over the ampacity is OVER on the numbers", "(rail 5v peak load): OVER" in t
      and "INCOMPLETE" not in t, t)

section("harness: connector mates and the ends no mate covers")
M = el.normalize({
    "components": {"plug": {"kind": "connector", "pins": {"1": {}, "2": {}, "3": {}}},
                   "jack": {"kind": "connector", "pins": {"1": {}, "2": {}}},
                   "loose": {"kind": "connector", "pins": {"1": {}}},
                   "mcu": {"kind": "board", "pins": {"A": {}, "B": {}}}},
    "harness": {"wires": {"w1": {"from": "plug.1", "to": "mcu.A"}, "w2": {"from": "jack.1", "to": "mcu.B"},
                          "w3": {"from": "plug.2", "to": "mcu.A"}, "w4": {"from": "loose.1", "to": "mcu.B"}},
                "mates": {"m1": {"a": "plug", "b": "jack"}}}})
t = el.harness_text(M)
check("a mate lists each pin pair and the wire on each side",
      "plug.1 - jack.1: wired both sides (w1, w2)" in t and "plug.2 - jack.2: wire w3 on plug only: nothing wired to jack.2" in t, t)
check("a pin with no partner on the other connector is named", "pins of plug with no same-named pin on jack: 3" in t, t)
check("a wire end on a connector that is in no mate is named", "in no mate: loose.1" in t, t)
M2 = el.normalize({"components": {"plug": {"kind": "connector", "pins": {"A": {}}}, "jack": {"kind": "connector", "pins": {"B": {}}}},
                   "harness": {"mates": {"m": {"a": "plug", "b": "jack", "pins": {"A": "B"}}}}})
check("an explicit pin map pairs A with B", "plug.A - jack.B: no wire on either side" in el.harness_text(M2))
check("no wires at all says how to add one", "No wires are recorded" in el.harness_text(el.Record()))

# ── seated ──────────────────────────────────────────────────────────────────

section("the seated check, against a scripted scene")


class Scene(ic.Scene):
    pass


def measure(query, **args):
    if query == "distance":
        x, y, z = args["a"]
        # Base.plate is the box [0,0,0]-[60,40,10]
        dx = max(0 - x, 0, x - 60)
        dy = max(0 - y, 0, y - 40)
        dz = max(0 - z, 0, z - 10)
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        inside = 0 < x < 60 and 0 < y < 40 and 0 < z < 10
        return {"distance_mm": round(d, 4), "relation": "inside" if inside else ("touching" if d == 0 else "apart")}
    if query == "box_contact":
        lo = args["box_mm"][:3]
        d = max(0, lo[2] - 10)
        return {"distance_mm": d, "overlap_mm3": 0.0 if d else 100.0, "inside_fraction": 0.0 if d else 0.5}
    raise AssertionError(query)


scene = ic.Scene(["Base.plate", "Base.post", "Arm.link"], {"Base": ["Base.plate", "Base.post"], "Arm": ["Arm.link"]}, measure)
S = el.normalize({"components": {
    "on": {"kind": "board", "seat": {"body": "Base.plate", "at": [20, 20, 10]}},
    "inside": {"kind": "board", "seat": {"body": "Base.plate", "at": [20, 20, 5]}},
    "floating": {"kind": "board", "seat": {"body": "Base.plate", "at": [20, 20, 18]}},
    "tolerant": {"kind": "board", "seat": {"body": "Base.plate", "at": [20, 20, 18], "tol_mm": 9}},
    "boxon": {"kind": "board", "seat": {"body": "Base", "box": [10, 10, 10, 40, 30, 20]}},
    "boxup": {"kind": "board", "seat": {"body": "Base.plate", "box": [10, 10, 14, 40, 30, 20]}},
    "ghost": {"kind": "board", "seat": {"body": "Nowhere", "at": [0, 0, 0]}},
    "nobody": {"kind": "board", "seat": {"at": [0, 0, 0]}},
    "empty": {"kind": "board", "seat": {"body": "Base.plate"}},
    "none": {"kind": "servo"}}})
results, unseated = el.seat_results(S, scene)
by = {r.id: r for r in results}
check("a point on the face of its body: seated PASS", by["seated:on"].status == ic.PASS, by["seated:on"].line())
check("a point inside its body: seated PASS", by["seated:inside"].status == ic.PASS and "inside" in by["seated:inside"].measured)
check("a point 8 mm above it: FAIL with the number and the 0.5 mm allowed",
      by["seated:floating"].status == ic.FAIL and "8.000 mm from Base.plate" in by["seated:floating"].measured
      and "0.5 mm allowed" in by["seated:floating"].measured, by["seated:floating"].line())
check("the seat's own tolerance is used (9 mm lets 8 mm pass)", by["seated:tolerant"].status == ic.PASS)
check("a box resting on its part: PASS, naming how much is inside", by["seated:boxon"].status == ic.PASS
      and "50.0% of it is inside" in by["seated:boxon"].measured, by["seated:boxon"].line())
check("a box 4 mm above its body: FAIL", by["seated:boxup"].status == ic.FAIL and "4.000 mm" in by["seated:boxup"].measured,
      by["seated:boxup"].line())
check("a seat on a body the assembly lacks: NOT MEASURED, saying what the assembly has",
      by["seated:ghost"].status == ic.NOT_MEASURED and "Base.plate" in by["seated:ghost"].reason, by["seated:ghost"].line())
check("a seat with no body: NOT MEASURED", by["seated:nobody"].status == ic.NOT_MEASURED)
check("a seat with neither a point nor a box: NOT MEASURED, saying so",
      by["seated:empty"].status == ic.NOT_MEASURED and "no `at`" in by["seated:empty"].reason)
check("a component with no seat is listed as unseated (information), not a result",
      unseated == ["none"] and "seated:none" not in by)


def broken(query, **args):
    raise ic.MeasureError("kernel said no")


bad_results, _ = el.seat_results(S, ic.Scene(scene.bodies, scene.parts, broken))
check("a kernel that cannot answer makes every seat NOT MEASURED, never a pass",
      all(r.status == ic.NOT_MEASURED for r in bad_results) and "kernel said no" in bad_results[0].reason)

# ── the bill of materials ───────────────────────────────────────────────────

section("the bill of materials, electrical section")
lib_entry = {"id": "iec-6lr61-9v", "revision": "IEC 6LR61 rev", "params": {
    "mass_typ": {"value": 45.0, "unit": "g", "status": "single-source", "source": ["pwr-energizer-522"]}}}
E = el.normalize({"components": {
    "cell": {"kind": "battery", "part": "iec-6lr61-9v", "count": 2, "ratings": {"capacity_mah": Q(550)},
             "seat": {"body": "Base.plate", "at": [0, 0, 0]}},
    "servo": {"kind": "servo", "count": 3, "mass_g": Q(9.0, "datasheet"), "ratings": {"stall_a": 2.0}},
    "mcu": {"kind": "board", "part": "no-such-part"},
    "led": {"kind": "led", "mass_g": Q(0.3, "guess")}}})
lines = el.bom_lines(E, lambda lid: lib_entry if lid == "iec-6lr61-9v" else None)
by = {x.id: x for x in lines}
check("a library battery takes its mass from the entry, each 45 g, 90 g for two, with where it was read",
      by["cell"].mass_each_g == 45.0 and by["cell"].mass_total_g == 90.0 and "mass_typ" in by["cell"].mass_source
      and "pwr-energizer-522" in by["cell"].mass_source and by["cell"].revision == "IEC 6LR61 rev")
check("a stated mass is used, 27 g for three", by["servo"].mass_total_g == 27.0 and "stated: datasheet" in by["servo"].mass_source)
check("a component with no mass anywhere is MISSING, not 0", by["mcu"].mass_each_g is None and by["mcu"].mass_total_g is None)
check("  ...and a library id that is not found is said", any("was not found" in g for g in by["mcu"].gaps))
check("a guessed mass is kept and said to be a guess", by["led"].mass_each_g == 0.3 and any("mass: its source is a guess" in g for g in by["led"].gaps))
check("a rating with no source is a gap", any("rating stall_a" in g for g in by["servo"].gaps))
check("an unseated component is a gap, a seated one names its body",
      by["cell"].seat == "on Base.plate" and by["servo"].seat == "not seated" and any("not seated" in g for g in by["servo"].gaps))
total, missing = el.bom_totals(lines)
check("the total is a lower bound (117.3 g) and names the missing one", math.isclose(total, 90 + 27 + 0.3) and missing == ["mcu"], (total, missing))
md = bom.md(bom.build([], {}, [], lambda x: None), "assemblies/arm.py", "t", el.bom_md(lines))
check("the markdown says INCOMPLETE and that it is not added to the mechanical tables (a servo is counted once, where its body is)",
      "INCOMPLETE: at least 117.30 g" in md and "NOT added to the tables above" in md and "would count it twice" not in md and "| 2 | cell |" in md, md[-900:])
rows = el.bom_csv_rows(lines)
check("the CSV rows are in the BOM's columns, kind `electrical:...`, with MISSING and an INCOMPLETE total",
      all(len(r) == len(bom.CSV_COLUMNS) for r in rows) and rows[0][5] == "electrical:battery"
      and any(r[10] == "MISSING" for r in rows) and "INCOMPLETE" in rows[-1][12], rows[-1])
check("no electrical components: the section says none are recorded",
      "None recorded" in bom.md(bom.build([], {}, [], lambda x: None), "x", "t"))

section("the project's summary, and the file the person reads")
summary = "\n".join(el.summary(P))
check("project's summary counts the record and lists open problems", "Electrical (electrical.json):" in summary
      and "open problem" in summary, summary)
OKP = project("okp")
el.run(OKP, {"action": "add", "what": "component", "id": "reg", "data": {"kind": "regulator", "pins": {"OUT": {}}}})
el.run(OKP, {"action": "add", "what": "component", "id": "mcu", "data": {"kind": "board", "pins": {"V": {}}}})
el.run(OKP, {"action": "add", "what": "rail", "id": "5v", "data": {
    "voltage": Q(5), "supply": {"pin": "reg.OUT", "max_current": Q(3)},
    "loads": [{"pin": "mcu.V", "typ": Q(0.5), "max": Q(1.0)}]}})
s = "\n".join(el.summary(OKP))
check("project shows each rail's margin state", "rail 5v: OK: peak load 1 A" in s and "margin +2.000 A" in s, s)

raise SystemExit(report(min_checks=100))
