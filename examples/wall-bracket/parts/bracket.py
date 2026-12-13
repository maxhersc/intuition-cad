# A shelf bracket, printed lying on its side. Millimetres.
# In use: the back face (min x) is screwed to the wall, the shelf rests on the
# top face (max y). As built, +Y is "up the wall" and Z is across the bracket,
# so the profile is extruded in Z and every wall prints vertical.
P = {
    "height": 90,      # up the wall
    "depth": 80,       # how far the shelf arm reaches out
    "width": 25,       # across the bracket (the print's height)
    "plate": 6,        # wall plate and shelf arm thickness
    "web": 7,          # the diagonal brace's thickness
    "screw_d": 4.5,    # clearance for a 4 mm wood screw
}
H, D, W, T, B = P["height"], P["depth"], P["width"], P["plate"], P["web"]

def prism(points):
    wire = Part.makePolygon([V(x, y, 0) for x, y in points] + [V(*points[0], 0)])
    return Part.Face(wire).extrude(V(0, 0, W))

# the L: wall plate and shelf arm
shape = prism([(0, 0), (T, 0), (T, H - T), (D, H - T), (D, H), (0, H)])
# the brace, from low on the wall plate out to near the arm's tip
s = B * math.sqrt(2)
Y0 = 36            # where the brace meets the wall plate
brace = prism([(T, Y0), (D - 10, H - T), (D - 10 - s, H - T), (T, Y0 + s)])
shape = shape.fuse(brace).removeSplitter()

# two screw holes through the wall plate, along X
for y in (18, H - 22):
    shape = shape.cut(Part.makeCylinder(P["screw_d"] / 2, T + 2, V(-1, y, W / 2), V(1, 0, 0)))
add_body("bracket", shape)
ops.set_material("PLA", ["bracket"])
