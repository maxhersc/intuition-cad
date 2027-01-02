# A 1:16 or so RC car: rear axle driven by one brushed motor, front wheels
# steered by an SG90 servo. Millimetres, forward +X, Z up, standing on z = 0.
#
# The gears between motor and axle and the tie rod between the servo and the
# front wheels are not drawn: the worlds state their ratio, and the two front
# wheels turn together through a motion link.
P = {
    "wheelbase": 170,    # front axle to rear axle
    "track": 130,        # wheel centre to wheel centre, across
    "wheel_dia": 60,
    "wheel_width": 22,
    "steer": 28,         # how far the front wheels turn each way, degrees
    "nose": 42,          # the line sensor bar, ahead of the front axle
}
WB, TR, R, W = P["wheelbase"], P["track"], P["wheel_dia"] / 2, P["wheel_width"]
XF, XR, Y = WB / 2, -WB / 2, TR / 2
AX = 2.5                                     # axle radius
KP = Y - W / 2 - 12                          # the kingpins, across
Y_IN = Y - W / 2                             # a wheel's inner face

def ycyl(r, y0, y1, x, z):
    return Part.makeCylinder(r, y1 - y0, V(x, y0, z), V(0, 1, 0))

def wheel(name, x, side, hub=0):
    """A wheel with a recess outside for the screw that keeps it on its axle, and a hub *hub* long inside."""
    y0, y1 = sorted((side * Y_IN, side * (Y_IN + W)))
    s = ycyl(R, y0, y1, x, R).cut(ycyl(AX + 0.1, y0 - 1, y1 + 1, x, R))
    # hollow from inside too, but for the hub
    a, b = sorted((side * (Y_IN - 1), side * (Y_IN + 9)))
    s = s.cut(ycyl(R - 6, a, b, x, R).cut(ycyl(6, a, b, x, R)))
    face = side * (Y_IN + 14)
    a, b = sorted((face, side * (Y_IN + W + 1)))
    s = s.cut(ycyl(R - 6, a, b, x, R))
    # a web is left round the screw, narrower than the bore, so its head holds the wheel
    web = ycyl(6, *sorted((side * (Y_IN + 12), face)), x, R).cut(ycyl(1.7, *sorted((side * (Y_IN + 11), face + side)), x, R))
    s = s.fuse(web)
    if hub:
        inner = sorted((side * (Y_IN - hub), side * (Y_IN + 1)))
        s = s.fuse(ycyl(5, *inner, x, R).cut(ycyl(AX + 0.1, inner[0] - 1, inner[1] + 1, x, R)))
    add_body(name, s.removeSplitter())
    add_body(name + "Screw", library_part("iso-4762-m3", length_mm=10).at(
        (x, face, R), x="+X", z="+Y" if side > 0 else "-Y"))

# ── the chassis: a plate, bearing blocks for the rear axle, forks in front ──
ZP = R + 8                                   # the plate's underside
plate = Part.makeBox(WB + 50, 62, 4, V(XR - 25, -31, ZP))
chassis = plate
for s in (1, -1):
    block = Part.makeBox(18, 8, ZP - R + 10, V(XR - 9, 23 if s > 0 else -31, R - 8))
    chassis = chassis.fuse(block)
    arms = Part.makeBox(14, abs(KP) + 7 - 20, 4, V(XF - 7, 20 if s > 0 else -abs(KP) - 7, ZP))
    low = Part.makeBox(14, abs(KP) + 7 - 20, 4, V(XF - 7, 20 if s > 0 else -abs(KP) - 7, R - 12))
    post = Part.makeBox(14, 8, ZP - R + 12, V(XF - 7, 20 if s > 0 else -28, R - 12))
    chassis = chassis.fuse([arms, low, post])
nose = Part.makeBox(P["nose"] - 20 + 6, 16, 4, V(XF + 20, -8, ZP))
drop = Part.makeBox(5, 16, ZP - 11.6, V(XF + P["nose"] - 1, -8, 11.6))
chassis = chassis.fuse([nose, drop]).removeSplitter()
chassis = chassis.cut(ycyl(AX + 0.15, -40, 40, XR, R))
for s in (1, -1):
    chassis = chassis.cut(Part.makeCylinder(1.7, 40, V(XF, s * KP, R - 20)))
add_body("Chassis", chassis)

# ── the rear axle: a steel rod with a wheel screwed on each end ─────────────
axle = ycyl(AX, -(Y_IN + 11.8), Y_IN + 11.8, XR, R)
for s in (1, -1):
    axle = axle.cut(ycyl(1.25, *sorted((s * (Y_IN + 2), s * (Y_IN + 12))), XR, R))
add_body("RearAxle", axle, kind="stock")
# their long hubs run up to the bearing blocks, so the axle cannot slide sideways
wheel("WheelRL", XR, 1, hub=Y_IN - 31.3)
wheel("WheelRR", XR, -1, hub=Y_IN - 31.3)

# ── the front: each knuckle turns on a screw between the fork's two arms ────
for side, s in (("L", 1), ("R", -1)):
    k = Part.makeCylinder(6.5, ZP - R + 8 - 0.6, V(XF, s * KP, R - 8 + 0.3))
    k = k.fuse(ycyl(AX, *sorted((s * KP, s * (Y_IN + 11.8))), XF, R))
    k = k.fuse(ycyl(4.5, *sorted((s * KP, s * (Y_IN - 0.5))), XF, R)).removeSplitter()
    k = k.cut(Part.makeCylinder(1.6, 60, V(XF, s * KP, 0)))
    k = k.cut(ycyl(1.25, *sorted((s * (Y_IN + 2), s * (Y_IN + 12))), XF, R))
    add_body("Knuckle" + side, k)
    add_body("Kingpin" + side, library_part("iso-4762-m3", length_mm=30).at(
        (XF, s * KP, ZP + 4), x="+X", z="+Z"))
    add_body("KingNut" + side, library_part("iso-4032-m3").at((XF, s * KP, R - 12), x="+X", z="-Z"))
    wheel("WheelF" + side, XF, s)

# ── what is bought, stuck to the plate with foam tape ───────────────────────
TOP = ZP + 4
def bought(name, size, at, grams, why):
    add_body(name, Part.makeBox(*size, V(*at)), kind="bought", mass_g=grams, mass_source=why)
bought("Battery", (70, 35, 18), (-35, -17.5, TOP), 95, "guess: a 2S 1300 mAh LiPo pack")
bought("Motor", (38, 28, 28), (XR - 20, -14, TOP), 50, "guess: a 180-size brushed motor and its mount")
bought("Electronics", (22, 30, 8), (38, -15, TOP), 15, "guess: receiver, speed controller and board")
bought("Servo", (23, 12, 24), (XF - 20, -6, TOP), 9, "datasheet: TowerPro SG90 product page, '9 g'")
bought("LineBar", (4, 56, 1.6), (XF + P["nose"], -28, 10), 4, "guess: a bar of reflectance sensors")
ops.set_material("PLA", ["Chassis", "KnuckleL", "KnuckleR", "WheelFL", "WheelFR", "WheelRL", "WheelRR"])
ops.set_material("steel", ["RearAxle"])
paint(["WheelFL", "WheelFR", "WheelRL", "WheelRR"], (40, 42, 46), "rubber")

# ── parts and joints: a positive wheel turn rolls the car forward ───────────
make_part("Car", ["Chassis", "Battery", "Motor", "Electronics", "Servo", "LineBar",
                  "KingpinL", "KingNutL", "KingpinR", "KingNutR"], grounded=True)
make_part("Rear", ["RearAxle", "WheelRL", "WheelRLScrew", "WheelRR", "WheelRRScrew"])
joint("drive", moving="Rear", fixed="Car", kind="revolute", origin=(XR, 0, R), axis="y")
for side, s in (("L", 1), ("R", -1)):
    make_part("Steer" + side, ["Knuckle" + side])
    make_part("Front" + side, ["WheelF" + side, "WheelF" + side + "Screw"])
    joint("steer" + side, moving="Steer" + side, fixed="Car", kind="revolute",
          origin=(XF, s * KP, R), axis="z", range=(-P["steer"], P["steer"]))
    joint("roll" + side, moving="Front" + side, fixed="Steer" + side, kind="revolute",
          origin=(XF, s * Y, R), axis="y")
link("tie rod", "steerL", "steerR", 1)
