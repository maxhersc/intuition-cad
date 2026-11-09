"""The boards family of the parts library (Raspberry Pi 5, Pi 4 Model B, Zero 2 W).

No kernel, no model, no network. What is load-bearing:

  * Every number is read from Raspberry Pi Ltd's own mechanical drawing and
    is `single-source` (one publisher, one kind): nothing here may claim
    `verified`.
  * The numbers agree with themselves: holes inside the outline and
    symmetric, ports on the edge they face, the derived hole columns the sum
    of what the drawing states.
  * For the two boards `agents.design_knowledge.BOARDS` also describes
    (Pi 5, Pi 4), size, hole centres and port positions agree with it. BOARDS
    is compared against, never a source and never changed (migration is
    PARTS_LIBRARY.md section 6).
  * A neighbouring board that was not entered (Pi 3, Pico) is answered "none",
    and "Raspberry Pi" alone asks.
"""

from _harness import check, report, section

import parts_library as pl
from agents.design_knowledge import BOARDS

LIB = pl.load()
IDS = {"rpi-5-b", "rpi-4-b", "rpi-zero-2-w"}


def v(e, n):
    return float(e["params"][n]["value"])


def evalf(x, e):
    if isinstance(x, (int, float)):
        return float(x)
    return pl._evaluate(x, {n: float(p["value"]) for n, p in e["params"].items()})


section("the library loads and the family is exactly these ids")
check("no problems", LIB.problems == [], LIB.problems)
boards = {i for i, e in LIB.entries.items() if e["category"] == "board"}
check("the exact set of board ids", boards == IDS, boards)

section("each entry against itself")
for eid in sorted(IDS):
    e = LIB.entries[eid]
    L, W = v(e, "length"), v(e, "width")
    check(f"{eid}: every param single-source or derived, none verified",
          all(p["status"] == "single-source" for p in e["params"].values()))
    check(f"{eid}: PCB thickness is not invented", "thickness" not in " ".join(e["params"]))
    check(f"{eid}: hole_x1 = hole_x0 + hole_dx", abs(v(e, "hole_x1") - v(e, "hole_x0") - v(e, "hole_dx")) < 1e-9)
    # the long axis is NOT symmetric on the Pis (the right pair sits 23.5 mm
    # from the right edge, 3.5 mm in from the left); the short axis is
    check(f"{eid}: holes symmetric across the width",
          abs(v(e, "hole_y0") + v(e, "hole_y1") - W) < 1e-9)
    check(f"{eid}: right hole column inside the length", v(e, "hole_x1") < L)
    holes = [i for i in e["interfaces"] if i["kind"] == "hole"]
    ports = [i for i in e["interfaces"] if i["kind"] == "port"]
    check(f"{eid}: four holes, all inside", len(holes) == 4 and all(
        0 < evalf(h["frame"]["origin"][0], e) < L and 0 < evalf(h["frame"]["origin"][1], e) < W for h in holes))
    for p in ports:
        o = [evalf(c, e) for c in p["frame"]["origin"]]
        ax = p["frame"]["axis"]
        on_edge = (ax == [1, 0, 0] and o[0] == L and 0 < o[1] < W) or (ax == [0, -1, 0] and o[1] == 0 and 0 < o[0] < L)
        check(f"{eid}.{p['name']}: on an edge, facing outward", on_edge, o)
        check(f"{eid}.{p['name']}: facing text matches axis", (p["facing"], ax) in (("+x", [1, 0, 0]), ("-y", [0, -1, 0])))
    check(f"{eid}: one source, drawing, facts", all(
        s["kind"] == "manufacturer-drawing" and s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07"
        for s in e["sources"].values()))

section("values pinned by hand from the drawings")
p5, p4, z = (LIB.entries[i] for i in ("rpi-5-b", "rpi-4-b", "rpi-zero-2-w"))
check("Pi 5 85 x 56, holes 58 x 49, hole dia 2.7", (v(p5, "length"), v(p5, "width"), v(p5, "hole_dx"), v(p5, "hole_dy"), v(p5, "hole_dia")) == (85, 56, 58, 49, 2.7))
check("Pi 5 has no corner radius (not dimensioned)", "corner_radius" not in p5["params"])
check("Pi 4 corner radius 3.0", v(p4, "corner_radius") == 3.0)
check("Pi 4 ethernet 45.75, USB 27 and 9", (v(p4, "port_ethernet_y"), v(p4, "port_usb_upper_y"), v(p4, "port_usb_lower_y")) == (45.75, 27, 9))
check("Pi 5 ethernet 10.2, USB 29.1 and 47", (v(p5, "port_ethernet_y"), v(p5, "port_usb_lower_y"), v(p5, "port_usb_upper_y")) == (10.2, 29.1, 47))
check("Zero 2 W 65 x 30, holes 58 x 23", (v(z, "length"), v(z, "width"), v(z, "hole_dx"), v(z, "hole_dy")) == (65, 30, 58, 23))
check("Zero 2 W ports at 12.4, 41.4, 54", (v(z, "port_mini_hdmi_x"), v(z, "port_micro_usb_data_x"), v(z, "port_micro_usb_power_x")) == (12.4, 41.4, 54))

section("against agents.design_knowledge.BOARDS (compared, not a source)")
for eid, bname in (("rpi-5-b", "Raspberry Pi 5"), ("rpi-4-b", "Raspberry Pi 4")):
    e, b = LIB.entries[eid], BOARDS[bname]
    check(f"{eid}: size agrees", (v(e, "length"), v(e, "width")) == tuple(b.size_mm))
    mine = sorted((evalf(h["frame"]["origin"][0], e), evalf(h["frame"]["origin"][1], e))
                  for h in e["interfaces"] if h["kind"] == "hole")
    check(f"{eid}: hole centres agree", mine == sorted(b.holes_mm), mine)
    theirs = {(c, edge, round(a, 2)) for c, edge, a in b.ports if a is not None}
    ours = set()
    for p in (i for i in e["interfaces"] if i["kind"] == "port"):
        o = [evalf(c, e) for c in p["frame"]["origin"]]
        ours.add((p["connector"], p["facing"], round(o[1] if p["facing"] == "+x" else o[0], 2)))
    # BOARDS says "USB-A" for what the library calls a stacked pair
    norm = {("USB-A" if c == "USB-A stacked pair" else c, f, a) for c, f, a in ours}
    extra = theirs - norm
    check(f"{eid}: every port the library holds is in BOARDS", norm <= theirs, norm - theirs)
    check(f"{eid}: BOARDS-only ports are the known audio-jack gap", all(c == "3.5 mm audio jack" for c, _, _ in extra), extra)

zero, bz = LIB.entries["rpi-zero-2-w"], BOARDS["Raspberry Pi Zero"]
check("rpi-zero-2-w: size agrees with the BOARDS Zero row", (v(zero, "length"), v(zero, "width")) == tuple(bz.size_mm))
check("rpi-zero-2-w: hole centres agree with the BOARDS Zero row", sorted(
    (evalf(h["frame"]["origin"][0], zero), evalf(h["frame"]["origin"][1], zero))
    for h in zero["interfaces"] if h["kind"] == "hole") == sorted(bz.holes_mm))

section("queries")
def hit(q): return pl.search(LIB, q)
for q, eid in (("Raspberry Pi 5", "rpi-5-b"), ("Pi 5", "rpi-5-b"), ("RPi 4", "rpi-4-b"),
               ("Raspberry Pi 4 Model B", "rpi-4-b"), ("Raspberry Pi Zero 2 W", "rpi-zero-2-w"),
               ("Pi Zero 2 W", "rpi-zero-2-w")):
    r = hit(q)
    check(f"{q!r} finds {eid} and no other", r["status"] == "found" and r["entry"] == eid, str(r)[:200])
for q in ("Raspberry Pi 3", "Arduino Uno R3"):
    r = pl.part(q, research=False)
    check(f"{q!r} is not answered with a neighbour's numbers", "No part in the library matches" in r, r[:120])
check("'Raspberry Pi' alone asks", hit("Raspberry Pi")["status"] == "ambiguous")
for q in ("Raspberry Pi 3", "Arduino Uno R3"):
    check(f"{q!r}: search says none", hit(q)["status"] == "none")

raise SystemExit(report(min_checks=70))
