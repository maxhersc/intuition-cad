# ruff: noqa: F821  -- the geom API (box, cylinder, body...) is injected by the kernel
# Reference robot arm in the geom-python vocabulary, written by hand.
def servo(x0, x1, y0, y1, z0, z1, shaft_at, shaft_axis, shaft_from, shaft_len=4):
    block = box(x1 - x0, y1 - y0, z1 - z0, center=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    c = list(shaft_at)
    k = "xyz".index(shaft_axis)
    c[k] = shaft_from + shaft_len / 2
    return block + cylinder(5, shaft_len, center=tuple(c), axis=shaft_axis)

def slab(x0, x1, y0, y1, z0, z1):
    return box(x1 - x0, y1 - y0, z1 - z0, center=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))

# base, with the yaw servo standing in a pocket, shaft up at (0, 0)
s_yaw = servo(-6, 17, -6.1, 6.1, 8, 37, (0, 0, 0), "z", 37)
base = slab(-45, 45, -45, 45, 0, 38).fillet(3, edges="vertical") - slab(-6.2, 17.2, -6.3, 6.3, 8, 40)
# turret: a plate on the yaw shaft, an upright holding the shoulder servo (shaft +y at z 60)
s_sh = servo(-6, 17, -14.5, 14.5, 53.9, 66.1, (0, 0, 60), "y", 14.5)
DY = -35   # the arm's plane sits near y = 0, so its tip points along +X
s_sh = s_sh.move(y=DY)
turret = slab(-20, 20, -55, 20, 38.5, 46) + slab(-10, 21, -18, 14.5, 46, 70).move(y=DY)
turret = turret - cylinder(5.6, 4, center=(0, 0, 40.5)) - slab(-6.2, 17.2, -14.7, 14.7, 53.7, 66.3).move(y=DY)
# upper arm: a plate on the shoulder shaft, a holder for the elbow servo at x 100
s_el = servo(94, 117, 20, 49, 53.9, 66.1, (100, 0, 60), "y", 49)
link1 = slab(-10, 110, 15, 20, 52, 68) + slab(90, 121, 20, 49, 50, 70)
link1 = link1 - cylinder(5.4, 6, center=(0, 17.5, 60), axis="y") - slab(93.8, 117.2, 20, 49.1, 53.7, 66.3)
s_el, link1 = s_el.move(y=DY), link1.move(y=DY)
# forearm on the elbow shaft, tip at x 195
link2 = (slab(90, 195, 50, 55, 54, 66) - cylinder(5.4, 6, center=(100, 52.5, 60), axis="y")).move(y=DY)

for name, solid in [("base", base), ("servo_yaw", s_yaw), ("turret", turret), ("servo_shoulder", s_sh),
                    ("upper_arm", link1), ("servo_elbow", s_el), ("forearm", link2)]:
    body(name, solid)
part("Base", ["base", "servo_yaw"], grounded=True)
part("Turret", ["turret", "servo_shoulder"])
part("Upper", ["upper_arm", "servo_elbow"])
part("Fore", ["forearm"])
joint("base_yaw", moving="Turret", fixed="Base", origin=(0, 0, 38), axis="z", range=(-90, 90))
joint("shoulder", moving="Upper", fixed="Turret", origin=(0, 0, 60), axis="y", range=(-90, 0))
joint("elbow", moving="Fore", fixed="Upper", origin=(100, 0, 60), axis="y", range=(-90, 0))
assert overlap(s_yaw, base) < 1 and overlap(s_sh, turret) < 1 and overlap(s_el, link1) < 1
assert overlap(s_yaw, turret) < 1 and overlap(s_sh, link1) < 1 and overlap(s_el, link2) < 1
