# A wall shelf: two printed brackets 300 mm apart under an oak plank.
# The bracket is designed lying on its side as it prints; turned 90 degrees
# about X it stands with its back on the wall (the plane x = 0) and its shelf
# face up at z = 90.
P = {"spacing": 300, "plank_length": 400}
first_y = (P["plank_length"] - P["spacing"]) / 2 + 25   # each bracket spans y -25..0 of its origin
use("parts/bracket.py", name="Left", rotate=(90, 0, 0), at=(0, first_y, 0), grounded=True)
use("parts/bracket.py", name="Right", rotate=(90, 0, 0), at=(0, first_y + P["spacing"], 0))
use("parts/plank.py", name="Shelf", at=(0, 0, 90))
