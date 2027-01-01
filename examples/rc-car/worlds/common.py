"""What both worlds of this car share: its tyres on the ground, and its motor and servo."""
import mujoco

WHEELS = {"Rear": ["WheelRL", "WheelRR"], "FrontL": ["WheelFL"], "FrontR": ["WheelFR"]}
RADIUS_MM, WIDTH_MM = 30.0, 22.0


def tyres(w, at, grip, ground=("table",)):
    """Roll on true cylinders in place of the wheels' faceted hulls, and grip each thing named in
    *ground* with the friction *grip*. *at* {wheel: its centre as built, mm}."""
    for part, wheels in WHEELS.items():
        for g in w.geoms(part):
            if g.name.split("|")[1] in wheels:
                g.contype = g.conaffinity = 0
        for name in wheels:
            x, y, z = (v * 1e-3 for v in at[name])
            half = WIDTH_MM * 0.5e-3
            w.body(part).add_geom(name=name, type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                                  size=[RADIUS_MM * 1e-3, half, 0], group=1,
                                  fromto=[x, y - half, z, x, y + half, z])
            for thing in ground:
                w.grip(name, thing, grip)


CENTRES = {"WheelRL": (-85, 65, 30), "WheelRR": (-85, -65, 30),
           "WheelFL": (85, 65, 30), "WheelFR": (85, -65, 30)}
