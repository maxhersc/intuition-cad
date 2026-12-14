# A two-stage spur gearbox, 9:1: a 12-tooth pinion drives a 36/12 compound
# gear, which drives a 36-tooth output gear. Module 1.5, involute 20 deg teeth.
# `gear_train` builds the plate, every gear on its axle, and the parts, joints
# and links that make the train turn together.
P = {
    "module": 1.5,
    "face_width": 6,
    "plate": 4,
}
ops.gear_train(teeth="12, 36/12, 36", module_mm=P["module"],
               thickness_mm=P["face_width"], frame_thickness_mm=P["plate"],
               angles_deg="0, 0", name_prefix="Gear")
ops.set_material("PLA")
