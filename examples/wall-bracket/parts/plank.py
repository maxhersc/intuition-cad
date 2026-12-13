# The shelf itself: a plank of oak, bought as a board and cut to length.
P = {"length": 400, "depth": 90, "thickness": 18}
add_body("plank", Part.makeBox(P["depth"], P["length"], P["thickness"]), kind="stock")
ops.set_material("oak", ["plank"])
