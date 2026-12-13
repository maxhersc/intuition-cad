# A snap-fit case for a Raspberry Pi Zero 2 W. Millimetres, Z up, the case's
# floor on the bed.
#
# The board's outline and mounting holes come from the parts library
# (`rpi-zero-2-w`: 65 x 30 mm, holes 58 x 23 mm apart). The library records no
# solid, PCB thickness or component heights, so the board here is a STAND-IN:
# a plate with those holes, said to stand for the library part, with the PCB
# thickness in P below as a figure to check on your board.
P = {
    "wall": 2.0,
    "floor": 2.0,
    "gap": 1.5,            # board edge to the inside of the wall
    "boss_h": 4.0,         # board underside above the floor
    "inner_h": 14.0,       # floor top to the case's rim
    "pcb": 1.2,            # NOT in the library: check your board
    "lid": 2.0,
    "fit": 0.2,            # lid skirt to case wall, each side
}
Wl, F, G, BH, IH, PCB = P["wall"], P["floor"], P["gap"], P["boss_h"], P["inner_h"], P["pcb"]
# From the parts library entry `rpi-zero-2-w` (the `part` tool shows it with its
# sources): the board's size, its mounting holes and its ports along the y = 0 edge.
# The entry has no solid, so `library_part` cannot place it; the numbers are copied.
BL, BW = 65.0, 30.0
HOLES = [(3.5, 3.5), (3.5, 26.5), (61.5, 3.5), (61.5, 26.5)]
PORTS = {"mini_hdmi": 12.4, "micro_usb_data": 41.4, "micro_usb_power": 54.0}
IL, IW = BL + 2 * G, BW + 2 * G               # inside of the case
OL, OW = IL + 2 * Wl, IW + 2 * Wl
RIM = F + IH                                  # top of the case wall
BX, BY, BZ = Wl + G, Wl + G, F + BH           # the board's corner (its frame origin)
holes = [V(BX + x, BY + y, BZ) for x, y in HOLES]

# ── the case: walls, floor, four bosses ─────────────────────────────────────
case = round_edges(Part.makeBox(OL, OW, RIM), 3, "vertical")
case = case.cut(round_edges(Part.makeBox(IL, IW, IH + 1, V(Wl, Wl, F)), 1, "vertical"))
for h in holes:
    case = case.fuse(Part.makeCylinder(3, BH, V(h.x, h.y, F)))
    case = case.cut(Part.makeCylinder(1.0, BH, V(h.x, h.y, F + 0.6)))   # pilot for M2.5
# the three ports on the board's y = 0 edge: slots open to the rim (no bridge)
for name, w in (("mini_hdmi", 13.0), ("micro_usb_data", 10.0), ("micro_usb_power", 10.0)):
    p = V(BX + PORTS[name], BY, BZ)
    case = case.cut(Part.makeBox(w, Wl + 2, RIM, V(p.x - w / 2, -1, BZ - 0.5)))
# two windows the lid's hooks snap into, one in each end wall (the long wall
# at y = 0 has the ports, and a window that ran into a port slot would leave
# its top hanging in the air instead of bridging)
HOOK_L, HOOK_Z = 7.5, RIM - 4.2
for x in (-1, OL - Wl - 1):
    case = case.cut(Part.makeBox(Wl + 2, 8.0, 2.0, V(x, OW / 2 - 4.0, HOOK_Z - 0.2)))
add_body("Case", case.removeSplitter())

# ── the lid: a plate, a skirt inside the walls, and two hooks ──────────────
fit, sk = P["fit"], 1.2
lid = round_edges(Part.makeBox(OL, OW, P["lid"], V(0, 0, RIM)), 3, "vertical")
skirt = round_edges(Part.makeBox(IL - 2 * fit, IW - 2 * fit, 5, V(Wl + fit, Wl + fit, RIM - 5)), 0.8, "vertical")
skirt = skirt.cut(Part.makeBox(IL - 2 * fit - 2 * sk, IW - 2 * fit - 2 * sk, 6,
                               V(Wl + fit + sk, Wl + fit + sk, RIM - 6)))
lid = lid.fuse(skirt)
for x0 in (Wl + fit - 0.8, OL - Wl - fit):
    lid = lid.fuse(Part.makeBox(0.8, HOOK_L, 1.4, V(x0, OW / 2 - HOOK_L / 2, HOOK_Z)))
# the skirt is cut back over the ports so the plugs clear it
for name, w in (("mini_hdmi", 13.0), ("micro_usb_data", 10.0), ("micro_usb_power", 10.0)):
    p = V(BX + PORTS[name], BY, BZ)
    lid = lid.cut(Part.makeBox(w, sk + fit + 1, 5, V(p.x - w / 2, Wl, RIM - 5)))
add_body("Lid", lid.removeSplitter())

# ── the board (a stand-in for the library part) and its four screws ───────
board = Part.makeBox(BL, BW, PCB, V(BX, BY, BZ))
for h in holes:
    board = board.cut(Part.makeCylinder(1.375, PCB + 2, V(h.x, h.y, BZ - 1)))
add_body("Pi", board, kind="bought", library="rpi-zero-2-w",
         mass_g=10, mass_source="guess: about 10 g; weigh yours")
screws = []
for i, h in enumerate(holes):
    n = f"Screw{i + 1}"
    add_body(n, library_part("iso-4762-m2.5", length_mm=6).at((h.x, h.y, BZ + PCB)))
    screws.append(n)

ops.set_material("PETG", ["Case", "Lid"])
make_part("Enclosure", ["Case", "Lid"] + screws, grounded=True)
mount("Pi", on="Enclosure", by=screws)
