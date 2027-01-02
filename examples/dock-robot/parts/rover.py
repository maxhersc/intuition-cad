# A small floor robot on two driven wheels and a ball, that charges at `dock.py`.
# Millimetres, forward +X, Z up, standing on z = 0.
P = {
    "long": 180, "wide": 130, "deck": 80,      # the body, and how high its top is
    "wheel_dia": 70, "wheel_width": 14,
    "axle_x": -30,                             # the driven axle, behind the middle
    "wall": 3,
}
L, B, H, R, W, X, T = P["long"], P["wide"], P["deck"], P["wheel_dia"] / 2, P["wheel_width"], P["axle_x"], P["wall"]
LOW = 18

def ycyl(r, y0, y1, x, z):
    return Part.makeCylinder(r, y1 - y0, V(x, y0, z), V(0, 1, 0))

# a box with its front corners cut off, so that it finds its own way into the dock
def outline(inset, z0, z1):
    x, y, c = L / 2 - inset, B / 2 - inset, 30
    pts = [V(-x, -y, z0), V(x - c, -y, z0), V(x, -y + c, z0), V(x, y - c, z0), V(x - c, y, z0), V(-x, y, z0)]
    return Part.Face(Part.makePolygon(pts + pts[:1])).extrude(V(0, 0, z1 - z0))

tub = outline(0, LOW, H - T).cut(outline(T, LOW + T, H))
tub = tub.cut(ycyl(5, -B, B, X, R))                          # the motors' shafts
tub = tub.cut(Part.makeCylinder(6, 20, V(L / 2 - 10, 0, 55), V(1, 0, 0)))       # the camera looks out
cup = Part.makeCylinder(11, 12, V(60, 0, LOW - 6)).cut(Part.makeSphere(9.3, V(60, 0, 9)))
add_body("Tub", tub.fuse(cup).removeSplitter())
lid = outline(0, H - T, H)
for s in (1, -1):                                            # room for the two charging plates
    lid = lid.cut(Part.makeBox(60, 48, 2, V(8, s * 31 - 24, H - 1)))
add_body("Lid", lid)
for s, n in ((1, "PlateL"), (-1, "PlateR")):
    add_body(n, Part.makeBox(60, 48, 1, V(8, s * 31 - 24, H - 1)), kind="stock")
add_body("Caster", Part.makeSphere(9, V(60, 0, 9)), kind="bought", mass_g=24, mass_source="calculated: an 18 mm steel ball")
for s, n in ((1, "L"), (-1, "R")):
    y0, y1 = sorted((s * (B / 2 + 3), s * (B / 2 + 3 + W)))
    wheel = ycyl(R, y0, y1, X, R).fuse(ycyl(4.5, *sorted((s * (B / 2 - T - 5), s * (B / 2 + 4))), X, R))
    add_body("Wheel" + n, wheel.removeSplitter())
    add_body("Motor" + n, Part.makeBox(64, 20, 22, V(X - 12, 31 if s > 0 else -51, R - 11)), kind="bought", mass_g=30,
             mass_source="guess: a yellow TT gear motor")

def bought(name, size, at, grams, why, colour=None):
    add_body(name, Part.makeBox(*size, V(*at)), kind="bought", mass_g=grams, mass_source=why, colour=colour)
bought("Capacitors", (50, 54, 18), (-5, -27, LOW + T), 40, "guess: two 20 F capacitors side by side")
bought("Camera", (6, 24, 24), (L / 2 - T - 6, -12, 43), 4, "guess: a small camera board")
bought("Board", (50, 50, 8), (-80, -25, LOW + T), 25, "guess: a small computer")
ops.set_material("pla", ["Tub", "Lid", "WheelL", "WheelR"])
ops.set_material("aluminum", ["PlateL", "PlateR"])
paint(["Lid"], "white")
paint(["WheelL", "WheelR"], "graphite")

make_part("Rover", ["Tub", "Lid", "PlateL", "PlateR", "Caster", "MotorL", "MotorR", "Capacitors", "Camera", "Board"])
make_part("Left", ["WheelL"])
make_part("Right", ["WheelR"])
for n in ("Left", "Right"):
    joint(n.lower(), moving=n, fixed="Rover", kind="revolute", axis="y", origin=(X, 0, R), range=(-100000, 100000))
