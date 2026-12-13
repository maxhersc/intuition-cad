# A 3-servo desk robot arm: base yaw, shoulder and elbow, each a TowerPro SG90
# micro servo from the parts library. Millimetres, Z up.
#
# Every servo is BOUGHT: its case comes from the library (`library_part`), it is
# MOUNTED in the link that carries it by two M2 screws through its tabs, and the
# next link is held on its output spline by an M2 horn screw. The joints are
# declared between a link and the servo that drives it, so `held`, `statics`
# and the sweep all read the arm as it would go together.
P = {
    "upper_arm": 60,     # shoulder axis to elbow axis
    "forearm": 70,       # elbow axis to the tip
    "plate": 4,          # link plate thickness
    "base_size": 110,
}
UA, FA, T, BS = P["upper_arm"], P["forearm"], P["plate"], P["base_size"]
SG = "towerpro-sg90"
# from the library entry (frame: Z out of the shaft, Z=0 under the tabs)
TAB_T, SHAFT_TOP, HOLES = 1.524, 13.3, (-20.2, 9.1)
SERVO_G = dict(mass_g=9, mass_source="datasheet: TowerPro SG90 product page, '9 g' "
                                     "(the library entry's revision line)")

def servo(name, at, x, z):
    add_body(name, library_part(SG).at(at, x=x, z=z), **SERVO_G)

def tab_screws(prefix, at, x, z, along):
    """Two M2 x 8 screws through a servo's tabs; `along` maps the servo's x
    to a world vector."""
    names = []
    for i, hx in enumerate(HOLES):
        p = V(*at) + along * hx + direction(z) * TAB_T
        n = f"{prefix}Screw{i + 1}"
        add_body(n, library_part("iso-4762-m2", length_mm=8).at((p.x, p.y, p.z), x=x, z=z))
        names.append(n)
    return names

def horn_screw(name, top, z):
    add_body(name, library_part("iso-4762-m2", length_mm=6).at(top, x="+X" if z != "+X" else "+Y", z=z))

def pilot(shape, points, axis):
    for p in points:
        shape = shape.cut(Part.makeCylinder(0.8, 9, p - axis * 8.5, axis))
    return shape

# ── base: a plate and a block with a pocket for the yaw servo ───────────────
ZS1 = 30                                     # S1's tab underside
base = Part.makeBox(BS, BS, 5, V(-BS / 2 + 15, -BS / 2, 0))
block = Part.makeBox(42, 18, ZS1 - 5, V(-26, -9, 5))
block = block.cut(Part.makeBox(23.6, 13, 18, V(-17.4, -6.5, ZS1 - 17.6)))
base = base.fuse(block).removeSplitter()
base = pilot(base, [V(hx, 0, ZS1) for hx in HOLES], V(0, 0, 1))
add_body("Base", base)
servo("S1", (0, 0, ZS1), "+X", "+Z")
s1_screws = tab_screws("S1", (0, 0, ZS1), "+X", "+Z", V(1, 0, 0))

# ── turret: a disc on S1's spline and a tower for the shoulder servo ───────
Z_TURRET = ZS1 + SHAFT_TOP
ZS2 = Z_TURRET + T + 24                      # the shoulder axis height
Y_TAB2 = 8                                   # S2's tab underside, a plane y = 8
turret = Part.makeCylinder(20, T, V(0, 0, Z_TURRET))
tower = Part.makeBox(18, 19, ZS2 + 12 - Z_TURRET - T, V(-9, -11, Z_TURRET + T))
tower = tower.cut(Part.makeBox(12.8, 18, 23.4, V(-6.4, Y_TAB2 - 17.5, ZS2 - 17.3)))
turret = turret.fuse(tower).removeSplitter()
turret = turret.cut(Part.makeCylinder(1.1, T + 2, V(0, 0, Z_TURRET - 1)))
turret = pilot(turret, [V(0, Y_TAB2, ZS2 + hx) for hx in HOLES], V(0, 1, 0))
add_body("Turret", turret)
horn_screw("S1Horn", (0, 0, Z_TURRET + T), "+Z")
servo("S2", (0, Y_TAB2, ZS2), "+Z", "+Y")
s2_screws = tab_screws("S2", (0, Y_TAB2, ZS2), "+X", "+Y", V(0, 0, 1))

# ── upper arm: a plate on S2's spline, with a housing for the elbow servo ──
Y_UA = Y_TAB2 + SHAFT_TOP                    # the plate's inner face
ZE = ZS2 + UA                                # the elbow axis height
Y_TAB3 = Y_UA + T + 18                       # S3's tab underside, a plane
ua = Part.makeBox(16, T, UA + 20, V(-8, Y_UA, ZS2 - 8))
house = Part.makeBox(18, Y_TAB3 - Y_UA - T, 36, V(-9, Y_UA + T, ZE - 24))
house = house.cut(Part.makeBox(12.8, 18, 23.4, V(-6.4, Y_TAB3 - 17.5, ZE - 17.3)))
ua = ua.fuse(house).removeSplitter()
ua = ua.cut(Part.makeCylinder(1.1, T + 2, V(0, Y_UA - 1, ZS2), V(0, 1, 0)))
ua = pilot(ua, [V(0, Y_TAB3, ZE + hx) for hx in HOLES], V(0, 1, 0))
add_body("UpperArm", ua)
horn_screw("S2Horn", (0, Y_UA + T, ZS2), "+Y")
servo("S3", (0, Y_TAB3, ZE), "+Z", "+Y")
s3_screws = tab_screws("S3", (0, Y_TAB3, ZE), "+X", "+Y", V(0, 0, 1))

# ── forearm: a plate on S3's spline, reaching out along +X ─────────────────
Y_FA = Y_TAB3 + SHAFT_TOP
fa = Part.makeBox(FA + 8, T, 16, V(-8, Y_FA, ZE - 8))
fa = fa.fuse(Part.makeCylinder(8, T, V(FA, Y_FA, ZE), V(0, 1, 0)))
fa = fa.cut(Part.makeCylinder(1.1, T + 2, V(0, Y_FA - 1, ZE), V(0, 1, 0)))
add_body("Forearm", fa.removeSplitter())
horn_screw("S3Horn", (0, Y_FA + T, ZE), "+Y")
ops.set_material("PLA", ["Base", "Turret", "UpperArm", "Forearm"])

# ── parts, mounts and joints ────────────────────────────────────────────────
make_part("BasePart", ["Base"] + s1_screws, grounded=True)
make_part("TurretPart", ["Turret", "S1Horn"] + s2_screws)
make_part("UpperArmPart", ["UpperArm", "S2Horn"] + s3_screws)
make_part("ForearmPart", ["Forearm", "S3Horn"])
mount("S1", on="BasePart", by=s1_screws)
mount("S2", on="TurretPart", by=s2_screws)
mount("S3", on="UpperArmPart", by=s3_screws)
joint("yaw", moving="TurretPart", fixed="S1", kind="revolute",
      origin=(0, 0, ZS1), axis="z", range=(-90, 90))
joint("shoulder", moving="UpperArmPart", fixed="S2", kind="revolute",
      origin=(0, Y_TAB2, ZS2), axis="y", range=(-60, 90))
joint("elbow", moving="ForearmPart", fixed="S3", kind="revolute",
      origin=(0, Y_TAB3, ZE), axis="y", range=(-90, 90))
