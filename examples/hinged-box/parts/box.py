# A small hinged box: a tray and a lid joined by a five-knuckle pin hinge
# along the back edge. Millimetres; the tray stands on the bed, Z up.
P = {
    "length": 80,
    "depth": 60,
    "tray_h": 30,
    "lid_h": 10,
    "wall": 2.6,
    "corner_r": 4,
    "pin_d": 4,
}
L, Dp, H, LH, Wl, R = P["length"], P["depth"], P["tray_h"], P["lid_h"], P["wall"], P["corner_r"]

def rounded_block(h, z0):
    blk = Part.makeBox(L, Dp, h, V(0, 0, z0))
    return round_edges(blk, R, "vertical")

tray = rounded_block(H, 0)
tray = tray.cut(round_edges(Part.makeBox(L - 2 * Wl, Dp - 2 * Wl, H, V(Wl, Wl, Wl)), R - Wl, "vertical"))
lid = rounded_block(LH, H)
lid = lid.cut(round_edges(Part.makeBox(L - 2 * Wl, Dp - 2 * Wl, LH - Wl, V(Wl, Wl, H)), R - Wl, "vertical"))
add_body("Tray", tray)
add_body("Lid", lid)

ops.hinge(base_body="Tray", lid_body="Lid", edge="max_y", pin_dia_mm=P["pin_d"], knuckles=5)

# The hinge axis is the printed pin's own axis. The printed pin is swapped for
# a steel ISO 2338 4 mm dowel pin from the parts library (hardware, bought),
# so the box can be taken apart by pushing the pin out.
pin = bbox("HingePin")
axis_at = ((pin[0] + pin[3]) / 2, (pin[1] + pin[4]) / 2, (pin[2] + pin[5]) / 2)
pin_len = pin[3] - pin[0]
ops.delete_bodies("HingePin")
add_body("DowelPin", library_part("iso-2338-d4", length_mm=pin_len).at(
    (pin[0], axis_at[1], axis_at[2]), x="+Y", z="+X"))

# Under each of the tray's three knuckles, a wedge from the back wall up to the
# barrel at 50 deg from horizontal, so the tray prints upright with no support.
# The lid's two knuckles sit between them and swing clear.
r = P["pin_d"] + 2 * 0.35            # the knuckle's outer radius (hinge: OD = 2 x bore)
gap = 0.4                            # the hinge's gap between knuckles
knuckle = (pin_len - 4 * gap) / 5
a = math.radians(50)
ty, tz = axis_at[1] + r * math.sin(a), axis_at[2] - r * math.cos(a)   # tangent point
low_z = tz - math.tan(a) * (ty - Dp)
tray = body("Tray")
for k in (0, 2, 4):
    x0 = pin[0] + k * (knuckle + gap)
    tri = Part.makePolygon([V(x0, Dp, low_z), V(x0, ty, tz), V(x0, Dp, axis_at[2]), V(x0, Dp, low_z)])
    tray = tray.fuse(Part.Face(tri).extrude(V(knuckle, 0, 0)))
ops.delete_bodies("Tray")
add_body("Tray", tray.removeSplitter())
make_part("Base", ["Tray", "DowelPin"], grounded=True)
make_part("Cover", ["Lid"])
# a positive angle about -X lifts the lid's front edge
joint("lid hinge", moving="Cover", fixed="Base", kind="revolute",
      origin=axis_at, axis="-x", range=(0, 110))
ops.set_material("PETG", ["Tray", "Lid"])
