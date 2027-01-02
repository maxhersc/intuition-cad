# A stool: something in the room that is a design too.
P = {"high": 420, "seat": 300, "leg": 30}
H, S, T = P["high"], P["seat"] / 2, P["leg"]
stool = Part.makeCylinder(S, 25, V(0, 0, H - 25))
for x in (1, -1):
    for y in (1, -1):
        stool = stool.fuse(Part.makeBox(T, T, H - 25, V(x * S * 0.62 - T / 2, y * S * 0.62 - T / 2, 0)))
add_body("Stool", stool.removeSplitter())
ops.set_material("pla", ["Stool"])
paint(["Stool"], "#8a6a45")
make_part("Seat", ["Stool"], grounded=True)
