"""The dynamics export on the real kernel (`kernel/athena_kernel/dyn_export.py`,
SIMULATION_DYNAMICS.md section 3.2): a design as rigid parts with mass, centre
and inertia from the exact solids, joints, links, and collision meshes.

Every expected number is worked here by hand, NOT read off the answer:

    Box   steel (7.85 g/cm3) 10 x 20 x 30 mm, x 5..15, y 0..20, z 0..30.
          m = 6000 mm3 x 7.85e-3 = 47.1 g, centre (10, 10, 15),
          Ixx = m (20^2 + 30^2) / 12 = 5102.5   g*mm^2
          Iyy = m (10^2 + 30^2) / 12 = 3925.0
          Izz = m (10^2 + 20^2) / 12 = 1962.5
    Cyl   steel r 5, h 40 along z at (40, 0, 0): m = 1000 pi x 7.85e-3 g,
          Izz = m r^2 / 2,  Ixx = Iyy = m (3 r^2 + h^2) / 12
    Both in ONE part: the parallel-axis rule about their common centre.
    Turned  the box turned 30 deg about z: I' = R I R^T, so
          Ixx' = Ixx cos^2 + Iyy sin^2, Ixy' = (Ixx - Iyy) sin cos.

What the tests keep true:

* THE MASS AND CENTRE ARE `simulate("mass")`'s, to its rounding (1e-4 g, mm).
* THE INERTIA IS THE EXACT SOLID'S, to 1e-6 relative.
* A BODY WITH NO MASS MAKES THE MODEL INCOMPLETE and is named, never zero.
* THE FOLDER IS KEPT BY THE DESIGN STATE: an unchanged design gets the same
  folder; an edit gets another.
* READ-ONLY: the design's fingerprint is unchanged.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, fresh, ok, run  # noqa: E402

RHO = 7.85e-3      # g per mm^3


def export(**args):
    reply = K.request("dynamics_export", timeout=120, **args)
    if reply["status"] != "success":
        print("   export failed:", reply["error"])
        return None
    return reply["export"]


def mass(**args):
    reply = K.request("measure", query="mass", args=args, timeout=120)
    return reply.get("measurement")


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def part(ex, name):
    return next((p for p in ex["parts"] if p["name"] == name), None) if ex else None


def rel(a, b):
    return abs(a - b) / max(abs(b), 1e-12)


section("a box and a cylinder: mass, centre and inertia by hand")
fresh()
ok("""
add_body('Box', Part.makeBox(10, 20, 30, V(5, 0, 0)))
add_body('Cyl', Part.makeCylinder(5, 40, V(40, 0, 0)))
ops.set_material('steel')
ops.make_component(component_name='BoxPart', body_names='Box', grounded='yes')
ops.make_component(component_name='CylPart', body_names='Cyl')
ops.joint(joint_name='Turn', component_one='CylPart', component_two='BoxPart',
          motion='revolute', origin_x_mm=40, origin_y_mm=0, origin_z_mm=0, axis='z')
""")
before = fingerprint()
ex = export()
box, cyl = part(ex, "BoxPart"), part(ex, "CylPart")
m_box = 6000 * RHO
check("the box's mass is volume x density", box and rel(box["mass_g"], m_box) < 1e-9,
      str(box and box["mass_g"]))
check("  ...and its centre is (10, 10, 15)",
      box and max(abs(a - b) for a, b in zip(box["com_mm"], (10, 10, 15))) < 1e-9,
      str(box and box["com_mm"]))
I = box and box["inertia_g_mm2"]
for k, (i, want) in enumerate(((0, m_box * (400 + 900) / 12),
                               (1, m_box * (100 + 900) / 12),
                               (2, m_box * (100 + 400) / 12))):
    check(f"  ...I{'xyz'[i]}{'xyz'[i]} = {want:.4f} g*mm^2",
          I and rel(I[i][i], want) < 1e-6, str(I and I[i][i]))
check("  ...and the products of inertia are zero",
      I and max(abs(I[0][1]), abs(I[0][2]), abs(I[1][2])) < 1e-6, str(I))
m_cyl = math.pi * 25 * 40 * RHO
J = cyl and cyl["inertia_g_mm2"]
check("the cylinder's Izz is m r^2 / 2", J and rel(J[2][2], m_cyl * 25 / 2) < 1e-6,
      str(J and J[2][2]))
check("  ...and Ixx = Iyy = m (3 r^2 + h^2) / 12",
      J and rel(J[0][0], m_cyl * (75 + 1600) / 12) < 1e-6
      and rel(J[1][1], m_cyl * (75 + 1600) / 12) < 1e-6, str(J))
check("  ...centred at (40, 0, 20)",
      cyl and max(abs(a - b) for a, b in zip(cyl["com_mm"], (40, 0, 20))) < 1e-9,
      str(cyl and cyl["com_mm"]))

answer = mass()
rows = {r["part"]: r for r in (answer or {}).get("parts", [])}
for name in ("BoxPart", "CylPart"):
    p = part(ex, name)
    r = rows.get(name)
    check(f"{name}: the export's mass is simulate('mass')'s (to its 1e-4 rounding)",
          p and r and abs(p["mass_g"] - r["mass_g"]) <= 1e-4,
          f"{p and p['mass_g']} vs {r and r['mass_g']}")
    check("  ...and so is its centre",
          p and r and max(abs(a - b) for a, b in zip(p["com_mm"], r["com_mm"])) <= 1e-4,
          f"{p and p['com_mm']} vs {r and r['com_mm']}")
check("the model is complete and names the base and the joint",
      ex and ex["complete"] and box["base"] and not cyl["base"]
      and [j["name"] for j in ex["joints"]] == ["Turn"], str(ex and ex["joints"]))
check("the base is on the table (its lowest point is at z = 0)",
      box and box.get("on_table") is True, str(box))
check("every body has a mesh written", ex and all(
    os.path.exists(b["mesh"]) for b in ex["bodies"].values()), str(ex and ex["bodies"]))
check("READ-ONLY: the design's fingerprint is unchanged", fingerprint() == before)

again = export()
check("an unchanged design is kept in the same folder",
      again and again["folder"] == ex["folder"] and again["hash"] == ex["hash"])


section("two bodies in one part: the parallel-axis rule")
fresh()
ok("""
add_body('Box', Part.makeBox(10, 20, 30, V(5, 0, 0)))
add_body('Cyl', Part.makeCylinder(5, 40, V(40, 0, 0)))
ops.set_material('steel')
ops.make_component(component_name='Both', body_names='Box,Cyl', grounded='yes')
""")
ex2 = export()
both = part(ex2, "Both")
M = m_box + m_cyl
c = [(m_box * a + m_cyl * b) / M for a, b in zip((10, 10, 15), (40, 0, 20))]
check("the part's centre is the mass-weighted one",
      both and max(abs(a - b) for a, b in zip(both["com_mm"], c)) < 1e-9,
      f"{both and both['com_mm']} vs {c}")
own_box = [m_box * (400 + 900) / 12, m_box * (100 + 900) / 12, m_box * (100 + 400) / 12]
own_cyl = [m_cyl * (75 + 1600) / 12, m_cyl * (75 + 1600) / 12, m_cyl * 25 / 2]
d_box = [10 - c[0], 10 - c[1], 15 - c[2]]
d_cyl = [40 - c[0], 0 - c[1], 20 - c[2]]


def pa(own, m, d, i):
    return own[i] + m * (sum(x * x for x in d) - d[i] * d[i])


want = [pa(own_box, m_box, d_box, i) + pa(own_cyl, m_cyl, d_cyl, i) for i in range(3)]
want_xy = -m_box * d_box[0] * d_box[1] - m_cyl * d_cyl[0] * d_cyl[1]
I2 = both and both["inertia_g_mm2"]
check("  ...its diagonal inertia is each body's moved by m d^2",
      I2 and all(rel(I2[i][i], want[i]) < 1e-6 for i in range(3)),
      f"{I2} vs {want}")
check("  ...and its Ixy is -sum m dx dy", I2 and rel(I2[0][1], want_xy) < 1e-6,
      f"{I2 and I2[0][1]} vs {want_xy}")
check("a design with two bodies moved to one part is a different state",
      ex2 and ex2["hash"] != ex["hash"])


section("a turned box: the tensor turns with it")
fresh()
ok("""
b = Part.makeBox(10, 20, 30, V(-5, -10, 0))
b.rotate(V(0, 0, 0), V(0, 0, 1), 30)
add_body('Box', b)
ops.set_material('steel')
ops.make_component(component_name='BoxPart', body_names='Box', grounded='yes')
""")
ex3 = export()
I3 = part(ex3, "BoxPart") and part(ex3, "BoxPart")["inertia_g_mm2"]
co, si = math.cos(math.radians(30)), math.sin(math.radians(30))
ixx, iyy = own_box[0], own_box[1]
check("Ixx' = Ixx cos^2 + Iyy sin^2",
      I3 and rel(I3[0][0], ixx * co * co + iyy * si * si) < 1e-6, str(I3))
check("Iyy' = Ixx sin^2 + Iyy cos^2",
      I3 and rel(I3[1][1], ixx * si * si + iyy * co * co) < 1e-6, str(I3))
check("Ixy' = (Ixx - Iyy) sin cos (FreeCAD's tensor carries the sign of -sum m x y)",
      I3 and rel(abs(I3[0][1]), abs((ixx - iyy) * si * co)) < 1e-6, str(I3))
check("  ...with the sign of the tensor, -integral of x y dm",
      I3 and (I3[0][1] < 0) == ((ixx - iyy) * si * co < 0), str(I3 and I3[0][1]))


section("a body with no mass makes the model INCOMPLETE")
fresh()
ok("""
add_body('Frame', Part.makeBox(40, 40, 10))
ops.set_material('pla')
add_body('Servo', Part.makeBox(23, 12, 29, V(0, 0, 10)))
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='ServoPart', body_names='Servo')
ops.joint(joint_name='J', component_one='ServoPart', component_two='FramePart',
          motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=10, axis='z')
""")
ex4 = export()
check("a body with no material and no stated mass is missing, and the model INCOMPLETE",
      ex4 and not ex4["complete"] and ex4["missing"] == ["Servo"],
      str(ex4 and (ex4["complete"], ex4["missing"])))
ex5 = export(masses={"Servo": {"mass_g": 9, "source": "datasheet: SG90 9 g"}})
sp = part(ex5, "ServoPart")
check("  ...a stated mass completes it, spread uniformly over the solid",
      ex5 and ex5["complete"] and sp and rel(sp["mass_g"], 9) < 1e-12
      and "Servo" in ex5["uniform"], str(ex5 and (ex5["complete"], ex5["uniform"])))
check("  ...whose inertia is the box's at 9 g: Izz = 9 (23^2 + 12^2) / 12",
      sp and rel(sp["inertia_g_mm2"][2][2], 9 * (529 + 144) / 12) < 1e-6,
      str(sp and sp["inertia_g_mm2"]))


section("the arm of _arm_fixture: a tree of three parts")
fresh()
ok(ARM)
ex6 = export()
names = [j["name"] for j in (ex6 or {}).get("joints", [])]
check("both joints, in tree order", names == ["Shoulder", "Elbow"], str(names))
check("one base, the grounded one, standing on the table",
      ex6 and [p["name"] for p in ex6["parts"] if p["base"]] == ["BasePart"]
      and part(ex6, "BasePart")["on_table"], str(ex6 and ex6["parts"]))
check("the base's tree holds every part", ex6 and part(ex6, "BasePart")["subtree"]
      == ["BasePart", "Link1Part", "Link2Part"])

raise SystemExit(report(min_checks=27))
