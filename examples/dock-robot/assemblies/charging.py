# The rover home in its dock, as it stands when it charges. (What moves is tried in worlds/home.py.)
P = {"in_by": 92}        # from the dock's wall to the rover's middle
dock = use("parts/dock.py", name="dock", grounded=True)
rover = use("parts/rover.py", at=(P["in_by"] + 2, 0, 0), rotate=(0, 0, 180), name="rover")
