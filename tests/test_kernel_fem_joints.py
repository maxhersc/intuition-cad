"""`pose` and `joints` in `stress`, `modal` and `buckling`, on the REAL kernel
(docs/sim/fem-joints.md; `kernel/athena_kernel/fem_pose.py`, `fem_joints.py`).

A pose is computed on copies; a joint record between two analysed bodies can be modelled as
the joint it is (free, or held) instead of as a weld. THE TOLERANCES ARE MEASURED, NOT
CHOSEN (this machine, 2026-12-23, gmsh 4.15.0, ccx 2.23, second-order tetrahedra), steel E
200 GPa, nu 0.3:

  A COLUMN BETWEEN TWO PINS, 10 x 10 mm, a pin through each end, both joints `free`, against
    Euler pi^2 E I / L^2 for L from pin to pin:
        L 200 (L/h 20): 40 779 N against 41 123: -0.84 % (Engesser's shear alone -0.64 %)
        L 400 (L/h 40): 10 259 N against 10 281: -0.22 % (shear alone -0.16 %)
    Welded (the default, bonded where the pin touches its hole) it reads 1.97 times Euler.
  A TOGGLE of two equal pinned bars, L 200, 8 x 8 mm, posed to rise at `a` from the
    horizontal, F down on the apex: each bar carries F / (2 sin a):
        a 20: 1461.87 N against 1461.90; a 40: 777.86 against 777.86          (tol 0.05 %)
    and each bar buckles at N = pi^2 E I / L^2, so the toggle at F = 2 sin(a) N:
        a 20: 11 522 N, a 40: 21 654 N, measured -0.5 % and -0.6 %          (tol 1.5 %)
    with the apex kept in the plane. Left free sideways, the same toggle goes sideways
    first, at 0.66 and 0.38 of that: a pinned chain has nothing else to stop it.
  A HINGE THAT CARRIES NO MOMENT: a bar 200 x 10 x 10 mm butted between two blocks, 10 N/mm
    down on it. Both joints free it is a simply supported beam, 5 w L^4 / 384 EI plus shear
    w L^2 / (8 k G A) = 1.2578 mm: -0.10 %. Welded, or both held, it is a clamped beam,
    w L^4 / 384 EI plus shear = 0.2578 mm, 4.88 times stiffer: -1.2 % and -0.13 % (a weld's
    end face cannot shrink sideways, an averaged one can), and each held joint reads the
    clamped end's moment w L^2 / 12 = 33.33 N m: -0.09 %.
  A SPRING k at one end, the other free: its moment by slope matching,
    k th0 / (1 + k L / 3EI) with th0 = w L^3 / 24 EI: 22.22 N m.
  A RIGID TURN: one arm posed at 30 and 90 deg with the load turned with it against the arm
    as built: displacement within 0.002 %, the stress away from the clamp within 0.05 %.
  MODES: a bar pinned at one end and free at the other has one motion at zero, set apart by
    counting, and first bends out of the pin's plane as a cantilever; in it at
    3.9266^2 / (2 pi L^2) sqrt(EI/rA) = 893.9 Hz: -0.63 %. The same bar on a spring of
    10 N m/rad swings at sqrt(k / J) / 2 pi = 10.997 Hz: -0.14 %. Pinned at both ends
    572.2 Hz: -0.40 %.
  STATICS: what each held joint carries under the arm's own weight at a pose is what the
    `statics` query says, worked from the same solids another way.

  TWO UNEQUAL BARS (120 and 170 mm), 300 N across and 700 N down on the apex, at two poses:
    the three forces by the apex's equilibrium, direction and sign: within 0.03 % (0.15 N off
    the plane, from the mesh). A held arm at a pose under a skew force: -r x F, all three
    components, within 2e-6 N m.

The figures above are the Mac's. On Linux (gmsh 4.15.2, ccx 2.24, whose meshes differ a
little) the same tolerances hold: the column reads 40 786 N.

A pose past a joint's limits and a joint that is not there are REFUSED; a machine that can
still move is NOT MEASURED naming the joint. The design's fingerprint does not change.

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import math
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
# a temporary folder of this module's own, so that another run's solve is not counted
tempfile.tempdir = os.environ["TMPDIR"] = tempfile.mkdtemp(prefix="athena-joints-")

from _harness import check, report, section

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: steel, E 200 GPa, nu 0.3 (the validation case's own numbers)"
MAT = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC)
RHO = dict(density_g_cm3=7.85, density_source=SRC)
E, G, PI = 2e5, 2e5 / 2.6, math.pi


def ask(query, **args):
    reply = K.request("measure", query=query, args={**MAT, **args}, timeout=600)
    if reply["status"] != "success":
        return {"refused": (reply["error"] or "?").strip().splitlines()[-1], "summary": ""}
    return reply["measurement"]


def near(got, want, tol):
    return got is not None and abs(got / want - 1) <= tol


def part(name, bodies, grounded=False):
    return (f"ops.make_component(component_name='{name}', body_names='{bodies}'"
            + (", grounded='yes'" if grounded else "") + ")\n")


def joint(name, moving, fixed, at, motion="revolute", axis="y", extra=""):
    return (f"ops.joint(joint_name='{name}', component_one='{moving}', component_two='{fixed}', "
            f"motion='{motion}', origin_x_mm={at[0]}, origin_y_mm={at[1]}, origin_z_mm={at[2]}, "
            f"axis='{axis}'{extra})\n")


def ends(body):
    return [f'{body}:faces(at="min y")', f'{body}:faces(at="max y")']


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def by(answer):
    return {j["joint"]: j for j in answer.get("joints", [])}


# ── a column between two pins ───────────────────────────────────────────────

def column(length, h=10):
    fresh()
    ok(f"""
bar = Part.makeBox({length} + 16, {h}, {h}, V(-8, -{h}/2, -{h}/2))
for x in (0, {length}):
    bar = bar.cut(Part.makeCylinder(2, {h} + 2, V(x, -{h}/2 - 1, 0), V(0, 1, 0)))
add_body('Bar', bar)
add_body('PinA', Part.makeCylinder(2, {h} + 4, V(0, -{h}/2 - 2, 0), V(0, 1, 0)))
add_body('PinB', Part.makeCylinder(2, {h} + 4, V({length}, -{h}/2 - 2, 0), V(0, 1, 0)))
""" + part("Ground", "PinA", True) + part("BarPart", "Bar") + part("Head", "PinB")
       + joint("JA", "BarPart", "Ground", (0, 0, 0)) + joint("JB", "Head", "BarPart", (length, 0, 0)))


PUSH = dict(body="Bar", bodies=["PinA", "PinB"], fixed=ends("PinA"), mesh_mm=4,
            supports=[{"faces": ends("PinB"), "directions": "yz"}],
            loads=[{"faces": ends("PinB"), "force_n": [-1000, 0, 0]}])
PINS = {"JA": "free", "JB": "free"}

section("a column between two pins buckles at Euler's load")
column(200)
first = ask("buckling", **PUSH, joints=PINS)
if not first.get("measured") and "not found" in first.get("summary", ""):
    print("SKIP  the kernel has no working gmsh and ccx: " + first["summary"][:200])
    raise SystemExit(0)
P20 = PI ** 2 * E * 10 ** 4 / 12 / 200 ** 2
check("L/h 20: within 1.5 % below Euler (41 123 N), the shear a beam formula leaves out",
      near(first["critical_load_n"], P20, 0.015) and first["critical_load_n"] < P20,
      (first["critical_load_n"], P20))
column(400)
P40 = PI ** 2 * E * 10 ** 4 / 12 / 400 ** 2
slim = ask("buckling", **PUSH, joints=PINS)
check("L/h 40: within 0.5 % below Euler (10 281 N), nearer than at L/h 20",
      near(slim["critical_load_n"], P40, 0.005)
      and slim["critical_load_n"] / P40 > first["critical_load_n"] / P20,
      (slim["critical_load_n"], P40))
check("it bends about the pins, across them it is clamped and does not",
      slim["modes"][0]["mostly_along"] == "z", slim["modes"][0])
weld = ask("buckling", **PUSH)
check("nothing said of the joints: bonded as before, and nearly twice the load",
      1.8 < weld["critical_load_n"] / P40 < 2.2, weld["critical_load_n"] / P40)
check("the summary says each joint is modelled as WELDED and what to pass instead",
      "joint 'JA' is modelled as WELDED" in weld["summary"]
      and "joint 'JB' is modelled as WELDED" in weld["summary"]
      and 'joints {"JA": "free"}' in weld["summary"], weld["summary"])
check("stated as welded, the same number and no advice",
      (lambda m: near(m["critical_load_n"], weld["critical_load_n"], 1e-4)
       and "welded, as stated" in m["summary"] and "WELDED" not in m["summary"])(
          ask("buckling", **PUSH, joints={"JA": "welded", "JB": "welded"})))
s = ask("stress", **PUSH, joints=PINS)
check("each pin carries the push, 1000 N along the bar, and no moment about itself",
      all(near(abs(j["force_n"][0]), 1000, 1e-4) and abs(j["torque_about_axis_nm"]) < 1e-9
          for j in s["joints"]), s["joints"])
check("the faces read off the solids are the pin and its hole, and are listed",
      all(sorted(f.split(":")[0] for f in j["faces"]) in (["Bar", "PinA"], ["Bar", "PinB"])
          and all("cylinder R2" in f for f in j["faces"]) for j in s["joints"]),
      [j["faces"] for j in s["joints"]])
check("the assumptions say a joint pulls as well as pushes and has no play",
      any("no play and no friction" in a for a in s["assumptions"]))

# ── a toggle at two poses ───────────────────────────────────────────────────
section("a toggle: bar forces and the buckling load at two poses")
fresh()
ok("""
def bar(x0):
    b = Part.makeBox(216, 8, 8, V(x0 - 8, -4, -4))
    for x in (x0, x0 + 200):
        b = b.cut(Part.makeCylinder(2, 10, V(x, -5, 0), V(0, 1, 0)))
    return b
pin = lambda x: Part.makeCylinder(2, 12, V(x, -6, 0), V(0, 1, 0))
add_body('Bar1', bar(0)); add_body('Bar2', bar(200))
add_body('PinA', pin(0)); add_body('Apex', pin(200)); add_body('PinB', pin(400))
add_body('Rail', Part.makeBox(200, 5, 20, V(250, 6, -10)))
""" + part("Ground", "PinA,Rail", True) + part("One", "Bar1,Apex") + part("Two", "Bar2")
   + part("Slide", "PinB") + joint("J1", "One", "Ground", (0, 0, 0))
   + joint("J2", "Two", "One", (200, 0, 0)) + joint("J3", "Slide", "Two", (400, 0, 0))
   + joint("J4", "Slide", "Ground", (400, 0, 0), "slider", "x", ", loop=True")
   + "ops.joint_limit(joint_name='J1', min_angle_deg=-60, max_angle_deg=60)\n")
design = fingerprint()
N = PI ** 2 * E * 8 ** 4 / 12 / 200 ** 2
FREE3 = {"J1": "free", "J2": "free", "J3": "free"}


def toggle(a, **more):
    return {**dict(body="Bar1", bodies=["Bar2", "PinA", "Apex", "PinB"],
                   fixed=ends("PinA") + ends("PinB"), mesh_mm=4, joints=FREE3,
                   loads=[{"faces": ends("Apex"), "force_n": [0, 0, -1000]}],
                   pose={"J1": -a, "J2": 2 * a, "J3": -a}), **more}


for a, side in ((20, 0.66), (40, 0.38)):
    lean = math.sin(math.radians(a))
    m = ask("stress", **toggle(a))
    got = [math.hypot(*by(m)[j]["force_n"]) for j in FREE3] if m.get("measured") else []
    check(f"at {a} deg every joint carries F / (2 sin a) = {500 / lean:.2f} N",
          got and all(near(f, 500 / lean, 5e-4) for f in got), got)
    m = ask("buckling", **toggle(a, supports=[{"faces": ends("Apex"), "directions": "y"}]))
    want = 2 * lean * N
    check(f"at {a} deg it buckles at 2 sin(a) x Euler's load of one bar = {want:.0f} N",
          near(m.get("critical_load_n"), want, 0.015), (m.get("critical_load_n"), want))
    m = ask("buckling", **toggle(a))
    check(f"free to go sideways it does, near {side} of that, and mode 1 says along y",
          near(m.get("critical_load_n"), side * want, 0.03)
          and m["modes"][0]["mostly_along"] == "y", m.get("critical_load_n", 0) / want)
check("the answer says the pose, its frame, and the summary starts with it",
      m["pose"]["values"]["J1"] == -40 and "WORLD axes" in m["pose"]["frame"]
      and "AS BUILT" in m["pose"]["frame"] and m["summary"].startswith("at the pose J1 -40"),
      m["summary"][:80])
flat = ask("stress", **toggle(0))
check("in a straight line it can move by a hair: NOT MEASURED naming a joint, no solver error",
      not flat["measured"] and "can move" in flat["summary"] and "'J2'" in flat["summary"]
      and "solver_failed" not in flat, flat["summary"])
crank = toggle(20, bodies=["Bar2", "PinA", "Apex", "PinB", "Rail"],
               fixed=ends("PinA") + ["Rail:faces()"])
RAIL = ['PinB:faces(at="max y")', 'Rail:faces(at="min y")']
m = ask("stress", **{**crank, "joints": {**FREE3, "J4": {"as": "held", "faces": RAIL}}})
thrust = 500 / math.tan(math.radians(20))
check("the slider that closes the loop, held, takes the bars' thrust F / (2 tan a) = 1373.7 N",
      near(abs(by(m)["J4"]["force_along_axis_n"]), thrust, 1e-3), by(m).get("J4"))
m = ask("stress", **{**crank, "joints": {**FREE3, "J4": {"as": "free", "faces": RAIL}}})
check("and free, the machine can move", not m["measured"] and "can move" in m["summary"],
      m["summary"])
m = ask("stress", **{**crank, "joints": {**FREE3, "J4": {"as": "held", "faces": RAIL}},
                     "pose": {"J1": -20, "J2": 30, "J3": -10}})
check("a pose that leaves the loop open is NOT MEASURED, saying how far",
      not m["measured"] and "'J4' does not close" in m["summary"] and "mm" in m["summary"],
      m["summary"])
check("the design is as it was", fingerprint() == design)

# ── what is refused ─────────────────────────────────────────────────────────
section("only what cannot be meant is refused")
for query, more in (("stress", {}), ("buckling", {}), ("modal", RHO)):
    args = toggle(20, pose={"J1": 80})
    if query == "modal":
        args.pop("loads")
    m = ask(query, **args, **more)
    check(f"{query}: a pose past a joint's limits is refused in Scene's own sentence",
          "outside its limits -60" in m.get("refused", ""), m)
check("a joint that is not there is refused, naming those that are",
      "no joint named 'elbow'" in ask("stress", **toggle(20, joints={"elbow": "free"}))
      .get("refused", ""))
check("a pose naming no joint of the design is refused",
      "no joint named" in ask("stress", **toggle(20, pose={"elbow": 3})).get("refused", ""))
m = ask("stress", **toggle(20, joints={"J1": "loose"}))
check("a word that is not a way to model a joint is NOT MEASURED with the ways",
      not m["measured"] and '"free", "held" or "welded"' in m["summary"], m["summary"])

section("two unequal bars, a load along neither, at two poses")
fresh()
ok("""
def bar(x0, L):
    b = Part.makeBox(L + 16, 8, 8, V(x0 - 8, -4, -4))
    for x in (x0, x0 + L):
        b = b.cut(Part.makeCylinder(2, 10, V(x, -5, 0), V(0, 1, 0)))
    return b
pin = lambda x: Part.makeCylinder(2, 12, V(x, -6, 0), V(0, 1, 0))
add_body('Bar1', bar(0, 120)); add_body('Bar2', bar(120, 170))
add_body('PinA', pin(0)); add_body('Apex', pin(120)); add_body('PinB', pin(290))
""" + part("G", "PinA", True) + part("One", "Bar1,Apex") + part("Two", "Bar2") + part("End", "PinB")
   + joint("J1", "One", "G", (0, 0, 0)) + joint("J2", "Two", "One", (120, 0, 0))
   + joint("J3", "End", "Two", (290, 0, 0)))
FX, FZ = 300.0, -700.0
for p1, p2 in ((-35, 75), (50, -20)):
    (x1, z1), (x2, z2) = ((math.cos(math.radians(a)), -math.sin(math.radians(a)))
                          for a in (p1, p1 + p2))
    # the apex in equilibrium: n1 d1 - n2 d2 + F = 0 (n a thrust, d along each bar)
    det = -x1 * z2 + x2 * z1
    n1, n2 = (FX * z2 - x2 * FZ) / det, (FX * z1 - x1 * FZ) / det
    m = ask("stress", body="Bar1", bodies=["Bar2", "PinA", "Apex", "PinB"], mesh_mm=4, joints=FREE3,
            fixed=ends("PinA") + ends("PinB"), pose={"J1": p1, "J2": p2},
            loads=[{"faces": ends("Apex"), "force_n": [FX, 0, FZ]}])
    got = by(m)
    check(f"at {p1}, {p2}: each joint's force by hand, direction and sign ({n1:.2f}, {n2:.2f} N)",
          m["measured"] and all(
              math.dist(got[j]["force_n"], (n * x, 0, n * z)) < 5e-4 * abs(n)
              and abs(got[j]["torque_about_axis_nm"]) < 1e-9
              for j, n, x, z in (("J1", n1, x1, z1), ("J2", n2, x2, z2), ("J3", n2, x2, z2))),
          {j: got[j]["force_n"] for j in got})

# ── a hinge carries no moment; welded it does ───────────────────────────────
section("a hinge that carries no moment, the same bar welded, and on a spring")
fresh()
ok("""
add_body('Base', Part.makeBox(20, 10, 10, V(-20, -5, -5)))
add_body('Bar', Part.makeBox(200, 10, 10, V(0, -5, -5)))
add_body('End', Part.makeBox(20, 10, 10, V(200, -5, -5)))
""" + part("BaseP", "Base", True) + part("BarP", "Bar") + part("EndP", "End")
   + joint("A", "BarP", "BaseP", (0, 0, 0)) + joint("B", "EndP", "BarP", (200, 0, 0)))
FA = ['Base:faces(at="max x")', 'Bar:faces(at="min x")']
FB = ['Bar:faces(at="max x")', 'End:faces(at="min x")']
I10, w, L = 10 ** 4 / 12, 10.0, 200
SHEAR = w * L * L / (8 * (5 / 6) * G * 100)
SIMPLE = 5 * w * L ** 4 / (384 * E * I10) + SHEAR
CLAMPED = w * L ** 4 / (384 * E * I10) + SHEAR
BEAM = dict(body="Bar", bodies=["Base", "End"], fixed=["Base:faces()", "End:faces()"], mesh_mm=4,
            loads=[{"faces": 'faces(at="max z")', "pressure_mpa": 1.0}],
            probes=[{"point": [100, 0, 0]}])


def sag(**joints):
    m = ask("stress", **BEAM, joints=joints)
    return m, (-m["probes"][0]["displacement_mm"][2] if m.get("measured") else None)


m, d = sag(A={"as": "free", "faces": FA}, B={"as": "free", "faces": FB})
check("both free: a simply supported beam, 1.2578 mm in the middle", near(d, SIMPLE, 0.002),
      (d, SIMPLE))
check("each end carries half the load, 1000 N, and the free joints turned by w L^3 / 24 EI",
      all(near(abs(j["force_n"][2]), 1000, 1e-5)
          and near(abs(j["turned_deg"]), math.degrees(w * L ** 3 / (24 * E * I10)), 0.01)
          for j in m["joints"]), m["joints"])
check("the reaction is the load", near(m["reaction_n"][2], 2000, 1e-5)
      and abs(m["reaction_n"][0]) < 0.1, m["reaction_n"])
m, d = sag(A="welded", B="welded")
check("welded: a clamped beam, 0.2578 mm, the known 4.88 times less", near(d, CLAMPED, 0.02),
      (d, CLAMPED))
m, d = sag(A={"as": "held", "faces": FA}, B={"as": "held", "faces": FB})
check("both held: a clamped beam too", near(d, CLAMPED, 0.003), (d, CLAMPED))
check("and each held joint reads the clamped end's moment, w L^2 / 12 = 33.33 N m",
      all(near(abs(j["torque_about_axis_nm"]), w * L * L / 12e3, 0.002) for j in m["joints"]),
      [j["torque_about_axis_nm"] for j in m["joints"]])
check("the reaction is the load with moments crossing the joints",
      near(m["reaction_n"][2], 2000, 1e-5) and abs(m["reaction_n"][0]) < 0.1, m["reaction_n"])
m, d = sag(A={"stiffness_nm_per_rad": 2000, "stiffness_source": SRC, "faces": FA},
           B={"as": "free", "faces": FB})
k = 2e6
TH = (w * L ** 3 / (24 * E * I10)) / (1 + k * L / (3 * E * I10))
check("on a spring of 2000 N m/rad the end carries k th, slope matched by hand (22.22 N m)",
      near(abs(by(m)["A"]["torque_about_axis_nm"]), k * TH / 1e3, 0.04),
      (by(m)["A"], k * TH / 1e3))
check("and the angle it turned is that moment over the stiffness",
      near(abs(by(m)["A"]["turned_deg"]),
           math.degrees(abs(by(m)["A"]["torque_about_axis_nm"]) / 2000), 1e-3), by(m)["A"])
m, _ = sag(A={"stiffness_nm_per_rad": 2000, "faces": FA}, B={"as": "free", "faces": FB})
check("a stiffness with no source is used and named as the caller's own estimate",
      m["measured"] and "joints.A.stiffness" in m["estimates"]
      and "own estimate of joints.A.stiffness" in m["summary"], m["summary"])
m, _ = sag(A="free", B="free")
check("no cylinder on the axis and no faces named: NOT MEASURED, saying what to name",
      not m["measured"] and "no cylindrical face on its axis" in m["summary"]
      and "Body:faces(...)" in m["summary"], m["summary"])

section("natural frequencies with a joint")
r = math.sqrt(E * I10 / (7.85e-9 * 100))


def hz(beta):
    return beta ** 2 / (2 * PI * L ** 2) * r


SWING = dict(body="Bar", bodies=["Base"], fixed="Base:faces()", mesh_mm=4, modes=3, **RHO)
m = ask("modal", **SWING, joints={"A": {"as": "free", "faces": FA}})
check("pinned and free: one motion at zero, counted and set apart",
      m["rigid_body_modes"]["count"] == 1
      and m["rigid_body_modes"]["frequencies_hz"][0] < 0.01
      and "counting" in m["rigid_body_modes"]["told_apart_by"], m["rigid_body_modes"])
check("across the pin it is a cantilever, about it 893.9 Hz (beta L 3.9266)",
      near(m["modes"][0]["frequency_hz"], hz(1.8751), 0.005)
      and near(m["modes"][1]["frequency_hz"], hz(3.9266), 0.01),
      [q["frequency_hz"] for q in m["modes"]])
J = 7.85e-9 * 100 * L * (L * L / 3 + 100 / 12)
m = ask("modal", **SWING, joints={"A": {"stiffness_nm_per_rad": 10, "faces": FA}})
check("on a 10 N m/rad spring the stiff bar swings at sqrt(k/J)/2pi = 10.997 Hz, not set apart",
      near(m["first_frequency_hz"], math.sqrt(1e4 / J) / (2 * PI), 0.004)
      and m["rigid_body_modes"]["count"] == 0, m["first_frequency_hz"])
m = ask("modal", **{**SWING, "bodies": ["Base", "End"]},
        supports=[{"faces": "End:faces()", "directions": "yz"}],
        joints={"A": {"as": "free", "faces": FA}, "B": {"as": "free", "faces": FB}})
check("pinned at both ends: 572.2 Hz", near(m["first_frequency_hz"], hz(PI), 0.008),
      m["first_frequency_hz"])

# ── one body turned; what a held joint carries ──────────────────────────────
section("a rigid turn by pose, and the joints' loads against `statics`")
fresh()
ok(ARM)
design = fingerprint()
ONE = dict(body="Link1", fixed='faces(at="min x")', mesh_mm=3,
           probes=[{"point": [50, 0, 30], "label": "top"}])
TIP = 'faces(at="max x")'
base = ask("stress", **ONE, loads=[{"faces": TIP, "force_n": [0, 0, -100]}])
check("with no pose the answer has no pose and no joints in it",
      "pose" not in base and "joints" not in base and "as_built_places" not in base)
for th in (30, 90):
    c, s = math.cos(math.radians(th)), math.sin(math.radians(th))
    m = ask("stress", **ONE, pose={"Shoulder": th},
            loads=[{"faces": TIP, "force_n": [-100 * s, 0, -100 * c]}])
    check(f"turned {th} deg with its load, the arm bends the same",
          near(m["max_displacement_mm"], base["max_displacement_mm"], 2e-4)
          and near(m["peak_away_from_constraints"]["von_mises_mpa"],
                   base["peak_away_from_constraints"]["von_mises_mpa"], 2e-3),
          (m["max_displacement_mm"], base["max_displacement_mm"]))
    p = m["probes"][0]
    check("a probe is a point of the body as built, carried with it",
          p["as_built_mm"] == [50, 0, 30] and p["body"] == "Link1"
          and math.dist(p["point_mm"], (50 * c + 5 * s, 0, 25 - 50 * s + 5 * c)) < 1e-3
          and near(p["von_mises_mpa"], base["probes"][0]["von_mises_mpa"], 0.01), p)
    check("the answer's places are given as built too",
          abs(m["as_built_places"]["max_displacement"]["at_mm"][0] - 100) < 1e-3
          and m["as_built_places"]["max_displacement"]["body"] == "Link1", m["as_built_places"])
wrong = ask("stress", **ONE, pose={"Shoulder": 90},
            loads=[{"faces": TIP, "force_n": [0, 0, -100]}])
check("a load keeps its WORLD direction: at 90 deg the same -Z force pulls along the arm",
      wrong["max_displacement_mm"] < 0.01 * base["max_displacement_mm"],
      wrong["max_displacement_mm"])
LAYERS = dict(body="Link1", fixed='faces(at="min x")', mesh_mm=4,
              print_frame=dict(build_axis="x", E_across_gpa=100, E_across_source=SRC,
                               interlayer_mpa=20, interlayer_source=SRC))
a = ask("stress", **LAYERS, loads=[{"faces": TIP, "force_n": [1000, 0, 0]}])
b = ask("stress", **LAYERS, loads=[{"faces": TIP, "force_n": [0, 0, -1000]}],
        pose={"Shoulder": 90})
check("a print's layers turn with the body: pulled across them at 90 deg as at 0",
      near(b["max_displacement_mm"], a["max_displacement_mm"], 2e-3)
      and near(b["print"]["across_layers"]["tension_across_layers"]["away_from_constraints_mpa"],
               10, 0.01), (a["max_displacement_mm"], b["max_displacement_mm"]))
for query, more in (("modal", {**RHO, "modes": 2}), ("buckling", {"modes": 2})):
    a = ask(query, **LAYERS, **more, **({} if query == "modal" else
                                        {"loads": [{"faces": TIP, "force_n": [-1000, 0, 0]}]}))
    b = ask(query, **LAYERS, **more, pose={"Shoulder": 90}, **({} if query == "modal" else
                                        {"loads": [{"faces": TIP, "force_n": [0, 0, 1000]}]}))
    key = "first_frequency_hz" if query == "modal" else "critical_load_n"
    check(f"{query}: the layers turn with the body there too", near(b.get(key), a[key], 1e-3),
          (a.get(key), b.get(key)))
# two meshes: 0.5 % on the displacement. With an infill, whose elements are walls, core or a
# mixture as the mesh falls, a mesh of 3.9 to 4.1 mm alone moves the displacement 2.3 % and the
# peak 5 % (ten meshes, 2026-12-30; Windows' two meshes here are 1.2 % apart)
FULL = {**LAYERS, "print_frame": {**LAYERS["print_frame"], "layer_mm": 0.2, "layer_source": SRC},
        "yield_mpa": 50, "yield_source": SRC, "orientations": True, "time_limit_s": 100}
for query, push, turned, more in (
        ("stress", [1000, 0, 0], [0, 0, -1000], {}),
        ("stress", [1000, 0, 0], [0, 0, -1000],
         {"infill": {"percent": 40, "wall_mm": 2}}),
        ("buckling", [-1000, 0, 0], [0, 0, 1000], {"modes": 2})):
    a = ask(query, **FULL, **more, loads=[{"faces": TIP, "force_n": push}])
    b = ask(query, **FULL, **more, loads=[{"faces": TIP, "force_n": turned}],
            pose={"Shoulder": 90})
    name = f"{query}{' with infill' if 'infill' in more else ''}"
    if not (a["measured"] and b["measured"]):
        check(f"{name}: the layers' whole answer at a pose", False, (a["summary"], b["summary"]))
        continue
    pa, pb = a["print"], b["print"]
    bend = 0.03 if "infill" in more else 0.01
    key = "max_displacement_mm" if query == "stress" else "critical_load_n"
    check(f"{name}: what governs, its angle to the layers and its layer are the body's own, the "
          f"same turned 90 deg with its load",
          pa["governs"] == pb["governs"] and near(b[key], a[key], bend)
          and near(pb["safety_factor"], pa["safety_factor"], 0.08 if "infill" in more else 0.03)
          and abs(pa["critical"]["angle_to_build_deg"] - pb["critical"]["angle_to_build_deg"]) < 3
          and pa["layer_at_critical"]["of"] == pb["layer_at_critical"]["of"]
          and pa["layer_at_critical"].get("area_mm2") is not None
          and near(pb["layer_at_critical"]["area_mm2"], pa["layer_at_critical"]["area_mm2"], 0.01),
          (pa, pb))
    check(f"{name}: and so is every way up it could be printed",
          len(a["orientations"]) == len(b["orientations"]) and
          all(x["up"] == y["up"] and x["governs"] == y["governs"] and near(y[key], x[key], bend)
              for x, y in zip(a["orientations"], b["orientations"])),
          (a["orientations"], b["orientations"]))
    if query == "buckling":
        check("buckling: the load's angle to the layers is the body's own at a pose",
              pa["along_the_load"]["E_gpa"] == pb["along_the_load"]["E_gpa"] == 100,
              (pa["along_the_load"], pb["along_the_load"]))
P = {"Shoulder": -30, "Elbow": 45}
HOLD = {"Shoulder": {"as": "held", "faces": ['Base:faces(at="max z")', 'Link1:faces(at="min z")']},
        "Elbow": {"as": "held", "faces": ['Link1:faces(at="max x")', 'Link2:faces(at="min x")']}}
WEIGHT = dict(body="Link1", bodies=["Link2", "Base"], fixed='Base:faces(at="min z")', gravity=True,
              mesh_mm=4, pose=P, **RHO)
m = ask("stress", **WEIGHT, joints=HOLD)
reply = K.request("measure", query="statics", args={"pose": P})["measurement"]
want = {j["joint"]: j["load"] for j in reply["joints"]}
check("each held joint holds the torque `statics` works out at that pose",
      all(near(abs(by(m)[n]["torque_about_axis_nm"]), abs(want[n]), 2e-3) for n in want),
      ({n: by(m)[n]["torque_about_axis_nm"] for n in want}, want))
check("and carries the weight outboard of it: 1.3857 and 0.6159 N",
      near(by(m)["Shoulder"]["force_n"][2], 0.1413 * 9.80665, 1e-3)
      and near(by(m)["Elbow"]["force_n"][2], 0.0628 * 9.80665, 1e-3),
      [j["force_n"] for j in m["joints"]])
PULL = (3.0, 20.0, -7.0)
m = ask("stress", **{**WEIGHT, "gravity": False}, joints=HOLD,
        loads=[{"faces": 'Link2:faces(at="max x")', "force_n": list(PULL)}])
c30, s30, c15, s15 = (f(math.radians(a)) for a in (30, 15) for f in (math.cos, math.sin))
TIP_AT = (100 * c30 + 80 * c15, 0.0, 25 + 100 * s30 - 80 * s15)     # turned up 30, then down 45
for name in ("Shoulder", "Elbow"):
    r = [t - p for t, p in zip(TIP_AT, by(m)[name]["at_mm"])]
    want_m = [-(r[1] * PULL[2] - r[2] * PULL[1]) / 1e3, -(r[2] * PULL[0] - r[0] * PULL[2]) / 1e3,
              -(r[0] * PULL[1] - r[1] * PULL[0]) / 1e3]
    check(f"{name}: the force and the whole moment -r x F, in world axes and with their signs",
          all(abs(g + f) < 1e-3 for g, f in zip(by(m)[name]["force_n"], PULL))
          and all(abs(g - q) < 2e-3 for g, q in zip(by(m)[name]["moment_nm"], want_m)),
          (by(m)[name]["moment_nm"], want_m))
OFF, TWIST = (4.0, 30.0, 12.0), (150.0, -400.0, 250.0)       # beside the tip, N mm
m = ask("stress", **{**WEIGHT, "gravity": False}, joints=HOLD,
        loads=[{"faces": 'Link2:faces(at="max x")', "point_loads": [
            {"at_mm": [t + o for t, o in zip(TIP_AT, OFF)], "force_n": list(PULL),
             "moment_nmm": list(TWIST)}]}])
r = [t + o - p for t, o, p in zip(TIP_AT, OFF, by(m)["Shoulder"]["at_mm"])]
want_m = [-(r[1] * PULL[2] - r[2] * PULL[1] + TWIST[0]) / 1e3,
          -(r[2] * PULL[0] - r[0] * PULL[2] + TWIST[1]) / 1e3,
          -(r[0] * PULL[1] - r[1] * PULL[0] + TWIST[2]) / 1e3]
check("a force and moment at a point of the world at the pose reach the shoulder whole",
      all(abs(g + f) < 1e-3 for g, f in zip(by(m)["Shoulder"]["force_n"], PULL))
      and all(abs(g - q) < 2e-3 for g, q in zip(by(m)["Shoulder"]["moment_nm"], want_m)),
      (by(m)["Shoulder"]["force_n"], by(m)["Shoulder"]["moment_nm"], want_m))
m = ask("stress", **WEIGHT, joints={**HOLD, "Elbow": {**HOLD["Elbow"], "as": "free"}})
check("the elbow let go, the forearm falls: NOT MEASURED naming it and what to pass",
      not m["measured"] and "'Elbow' is free" in m["summary"]
      and '{"Elbow": "held"}' in m["summary"], m["summary"])
m = ask("stress", body="Link2", fixed='faces(at="min x")', loads=[{"faces": TIP, "force_n":
        [0, 0, -1]}], mesh_mm=5, joints={"Shoulder": "free"})
check("a joint that is not between the analysed bodies is said to play no part",
      m["measured"] and "'Shoulder' is not between two analysed bodies" in m["summary"],
      m["summary"])
check("the design is as it was", fingerprint() == design)

# ── a slide, a gap, and a joint that is stopped another way ─────────────────
section("a slider with clearance, moved along its rail")
fresh()
ok("""
add_body('Rail', Part.makeBox(200, 10, 10, V(0, -5, -5)))
add_body('Car', Part.makeBox(40, 20, 20, V(0, -10, -10)).cut(
    Part.makeBox(42, 10.4, 10.4, V(-1, -5.2, -5.2))))
""" + part("RailP", "Rail", True) + part("CarP", "Car")
   + joint("Slide", "CarP", "RailP", (0, 0, 0), "slider", "x"))
CAR = dict(body="Rail", bodies=["Car"], fixed='faces(at="min x")', mesh_mm=4,
           pose={"Slide": 100}, probes=[{"point": [120, 0, 0]}],
           loads=[{"faces": 'Car:faces(at="max z")', "force_n": [0, 0, -100]}])
m = ask("stress", **CAR)
check("with a gap nothing joins them: NOT MEASURED, naming the joint that would",
      not m["measured"] and "'Slide' connects it" in m["summary"], m["summary"])
m = ask("stress", **CAR, joints={"Slide": "held"})
j = by(m).get("Slide", {})
sag120 = 100 * 120 ** 3 / (3 * E * I10) + 100 * 120 / ((5 / 6) * G * 100)
check("held at 100 mm it hangs from the rail where it stands: 100 N at x = 120",
      m["measured"] and near(j["force_n"][2], 100, 1e-4) and abs(j["at_mm"][0] - 120) < 2, j)
check("the four rail faces and the four inside the car carry it", len(j.get("faces", [])) == 8, j)
check("the rail bends as a cantilever loaded there (0.347 mm), within 3 %",
      near(-m["probes"][0]["displacement_mm"][2], sag120, 0.03),
      (m["probes"][0]["displacement_mm"], sag120))
m = ask("stress", **CAR, joints={"Slide": "free"})
check("free to slide, it can move", not m["measured"] and "'Slide' is free" in m["summary"],
      m["summary"])
PUSHED = {**CAR, "loads": [{"faces": 'Car:faces(at="max x")', "force_n": [50, 0, 0]}]}
m = ask("stress", **PUSHED, joints={"Slide": {"stiffness_n_per_mm": 100, "source": SRC}})
check("on a 100 N/mm spring 50 N slides it 0.5 mm",
      near(by(m)["Slide"]["slid_mm"], 0.5, 1e-3)
      and near(abs(by(m)["Slide"]["force_along_axis_n"]), 50, 1e-3), by(m).get("Slide"))

check("the reaction in the summary is plain numbers, the held end being in the joint's faces",
      "N against" in m["summary"] and "np.float" not in m["summary"], m["summary"])

section("a joint short-circuited by another body, and a ball")
fresh()
ok("""
add_body('Base', Part.makeBox(20, 10, 10, V(-20, -5, -5)))
add_body('Bar', Part.makeBox(60, 10, 10, V(0, -5, -5)))
add_body('Strap', Part.makeBox(40, 10, 3, V(-20, -5, 5)))
add_body('Ball', Part.makeSphere(4, V(100, 0, 0)).fuse(Part.makeBox(30, 4, 4, V(100, -2, -2))))
add_body('Cup', Part.makeBox(20, 20, 20, V(90, -10, -10)).cut(Part.makeSphere(4, V(100, 0, 0))).cut(
    Part.makeBox(30, 6, 6, V(100, -3, -3))))
""" + part("BaseP", "Base", True) + part("BarP", "Bar") + part("StrapP", "Strap")
   + part("BallP", "Ball") + part("CupP", "Cup")
   + joint("A", "BarP", "BaseP", (0, 0, 0)) + joint("Socket", "BallP", "CupP", (100, 0, 0), "ball"))
m = ask("stress", body="Bar", bodies=["Base", "Strap"], fixed="Base:faces()", mesh_mm=4,
        loads=[{"faces": TIP, "force_n": [0, 0, -10]}], joints={"A": {"as": "free", "faces": FA}})
check("a body bonded to both sides stops the joint, and the summary says so",
      m["measured"] and "SHORT-CIRCUITED" in m["summary"], m["summary"])
BALL = dict(body="Ball", bodies=["Cup"], fixed='Cup:faces(at="min x")', mesh_mm=3)
m = ask("stress", **BALL, loads=[{"faces": 'faces(at="max x")', "force_n": [0, 0, -10]}],
        joints={"Socket": "held"})
check("a ball held carries force and moment: 10 N, and 10 N x 30 mm = 0.3 N m",
      near(abs(by(m)["Socket"]["force_n"][2]), 10, 1e-3)
      and near(abs(by(m)["Socket"]["moment_nm"][1]), 0.3, 1e-3), by(m).get("Socket"))
m = ask("stress", **BALL, loads=[{"faces": 'faces(at="max x")', "force_n": [0, 0, -10]}],
        joints={"Socket": "free"})
check("free it swivels: NOT MEASURED", not m["measured"] and "'Socket' is free" in m["summary"],
      m["summary"])

section("found in review: what was answered wrongly, or not said")
fresh()
ok("""
add_body('Tube', Part.makeCylinder(8, 60).cut(Part.makeCylinder(4, 60)))
add_body('Rod', Part.makeCylinder(4, 100, V(0, 0, 30)).fuse(Part.makeBox(40, 6, 6, V(0, -3, 124))))
add_body('Post', Part.makeBox(20, 20, 5, V(90, -10, -5)).fuse(Part.makeCylinder(2, 40, V(100, 0, 0))))
add_body('Ring', Part.makeCylinder(20, 10, V(100, 0, 20)).cut(
    Part.makeCylinder(12, 10, V(100, 0, 20))))
add_body('Shelf', Part.makeBox(20, 10, 10, V(180, -5, -10)))
add_body('Flap', Part.makeBox(60, 10, 10, V(200, -5, -10)))
add_body('Sheet', Part.makeBox(100, 40, 0.5, V(0, 100, 0)))
add_body('Clip', Part.makeBox(20, 60, 1.1, V(0, 90, -0.3)).cut(Part.makeBox(20, 40, 0.5, V(0, 100, 0))))
""" + part("TubeP", "Tube", True) + part("RodP", "Rod") + part("PostP", "Post")
   + part("RingP", "Ring") + part("ShelfP", "Shelf") + part("FlapP", "Flap")
   + part("SheetP", "Sheet") + part("ClipP", "Clip")
   + joint("C", "RodP", "TubeP", (0, 0, 0), "cylindrical", "z")
   + joint("T", "RingP", "PostP", (100, 0, 0), "revolute", "z")
   + joint("F", "FlapP", "ShelfP", (200, 0, 0))
   + joint("S", "ClipP", "SheetP", (0, 0, 0), "slider", "x"))
ROD = dict(body="Rod", bodies=["Tube"], fixed="Tube:faces(at=\"min z\")", mesh_mm=4)
ARM_END = [{"faces": 'faces(at="max x")', "force_n": [0, 10, 0]}]
m = ask("stress", **ROD, loads=ARM_END, joints={"C": "held"})
c = by(m).get("C", {})
check("a cylindrical joint solved, held: 10 N at 40 mm is 0.4 N m about its axis",
      near(abs(c.get("torque_about_axis_nm", 0)), 0.4, 1e-3)
      and near(c["force_n"][1], -10, 1e-3), c or m["summary"])
SPRUNG = {"C": {"as": "held", "stiffness_nm_per_rad": 50, "source": SRC}}
m = ask("stress", **ROD, loads=ARM_END, joints=SPRUNG,
        supports=[{"faces": 'faces(at="max z")', "directions": "z"}])
c = by(m).get("C", {})
check("on a spring one way, it turns by M / k = 0.4584 deg, and is said to be free the other way",
      near(abs(c.get("turned_deg", 0)), math.degrees(0.4 / 50), 0.01)
      and "free to slide along its axis" in m["summary"], m["summary"])
m = ask("stress", **ROD, loads=[{"faces": 'faces(at="max x")', "force_n": [0, 1000, 0]}], joints={
    "C": {"as": "held", "stiffness_nm_per_rad": 50, "stiffness_n_per_mm": 1000, "source": SRC}},
        probes=[[4.1 * math.cos(k * PI / 4), 4.1 * math.sin(k * PI / 4), 45] for k in range(8)])
check("a probe in the tube's wall reads the tube, not the rod's node in the same place",
      all(p["body"] == "Tube" and math.hypot(*p["displacement_mm"]) < 0.5 for p in m["probes"]),
      [(p["body"], p["displacement_mm"]) for p in m["probes"]])
check("turned 46 deg by its load: said to be past a small-displacement solve",
      any("joint 'C' turned" in x and "small-displacement" in x for x in m["warnings"]),
      m["warnings"])
for name, spec, word in (("T", {"stiffness_n_per_mm": 5}, "revolute joint does not slide"),
                         ("S", {"stiffness_nm_per_rad": 5}, "slider joint does not turn")):
    body, other = {"T": ("Ring", "Post"), "S": ("Clip", "Sheet")}[name]
    m = ask("stress", body=body, bodies=[other], fixed=f'{other}:faces(at="min z")', mesh_mm=4,
            loads=[{"faces": 'faces(at="max z")', "force_n": [0, 0, -10]}], joints={name: spec})
    check(f"a stiffness the joint {name} has no motion for is NOT MEASURED, not a free joint",
          not m["measured"] and word in m["summary"], m["summary"])
m = ask("stress", body="Ring", bodies=["Post"], fixed='Post:faces(at="min z")', mesh_mm=4,
        loads=[{"faces": 'faces(at="max z")', "force_n": [0, 0, -10]}], joints={"T": "held"})
check("a pin 10 mm short of its bore's radius: used, and the summary says what fills the gap is not",
      m["measured"] and "10 mm smaller in radius than its bore" in m["summary"], m["summary"])
FLAP = dict(body="Flap", bodies=["Shelf"], fixed='Shelf:faces(at="min x")', mesh_mm=4)
DOWN = [{"faces": 'faces(at="max x")', "force_n": [0, 0, -10]}]
check("side by side they share a face and are bonded",
      ask("stress", **FLAP, loads=DOWN)["measured"])
for query, more in (("stress", {}), ("buckling", {})):
    m = ask(query, **FLAP, loads=DOWN, pose={"F": -30}, **more)
    check(f"{query}: posed so that they meet on an edge only, there is no resting shape: NOT "
          f"MEASURED, naming the joint (it read 1.5e9 mm)",
          not m["measured"] and "only along an edge" in m["summary"] and "'F'" in m["summary"],
          m["summary"])
m = ask("modal", **FLAP, pose={"F": -30}, modes=2, **RHO)
check("modal sets that swing apart, and does not call the joint welded",
      m["rigid_body_modes"]["count"] == 1 and m["modes"][0]["frequency_hz"] > 100
      and "WELDED" not in m["summary"] and "only along an edge" in m["summary"], m["summary"])
m = ask("stress", body="Sheet", bodies=["Clip"], fixed='faces(at="max x")', mesh_mm=4,
        loads=[{"faces": 'Clip:faces(at="max z")', "force_n": [0, 0, -1]}],
        joints={"S": "held"}, time_limit_s=100)
rows = by(m).get("S", {}).get("faces", [])
check("a slide's faces are those that face each other, not the back of a thin wall",
      rows and not any("-0.3)" in f or "0.8)" in f for f in rows), rows or m["summary"])

check("nothing left in the temporary folder",
      not glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))

raise SystemExit(report(min_checks=93))
