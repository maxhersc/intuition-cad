# What the rover charges at: it drives in between the wings, and an arm with two
# contacts comes down on the plates on its lid. The dock faces +X; its wall is at x = 0.
P = {
    "gap": 136,          # between the wings where the rover ends up
    "mouth": 210,        # and where it comes in
    "deck": 80,          # how high the rover's lid is
    "high": 118,         # the arm's axle
}
G, M, D, Z = P["gap"] / 2, P["mouth"] / 2, P["deck"], P["high"]
T = 4
wall = Part.makeBox(24, 2 * M, Z - 12, V(-24, -M, 0))
foot = Part.makeBox(70, 2 * M, 3, V(-94, -M, 0))             # behind it, so that it does not tip
body = wall.fuse(foot)
for s in (1, -1):
    pts = [V(0, s * M, 0), V(0, s * G, 0), V(30, s * G, 0), V(78, s * (M - T), 0), V(78, s * M, 0), V(0, s * M, 0)]
    body = body.fuse(Part.Face(Part.makePolygon(pts)).extrude(V(0, 0, 45)))
    body = body.fuse(Part.makeBox(16, 6, 22, V(-20, s * 24 - 3, Z - 13)))         # the arm's ears
body = body.cut(Part.makeCylinder(3.1, 80, V(-12, -40, Z), V(0, 1, 0)))
add_body("Stand", body.removeSplitter())

arm = Part.makeBox(92, 40, 6, V(-16, -20, Z - 3)).fuse(Part.makeCylinder(6, 40, V(-12, -20, Z), V(0, 1, 0)))
arm = arm.fuse(Part.makeBox(10, 72, 6, V(66, -36, Z - 3)))
pin = Part.makeCylinder(3, 54, V(-12, -27, Z), V(0, 1, 0))
add_body("Arm", arm.fuse(pin).removeSplitter())
for s, n in ((1, "ContactL"), (-1, "ContactR")):
    add_body(n, Part.makeCylinder(4, Z - 3 - D, V(71, s * 31, D)), kind="stock")
ops.set_material("pla", ["Stand", "Arm"])
ops.set_material("brass", ["ContactL", "ContactR"])
paint(["Stand"], "orange")
paint(["Arm"], "graphite")

make_part("Base", ["Stand"], grounded=True)
make_part("Lever", ["Arm", "ContactL", "ContactR"])
joint("lever", moving="Lever", fixed="Base", kind="revolute", axis="y", origin=(-12, 0, Z), range=(-80, 8))
