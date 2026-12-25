"""CONTACT between bodies in `stress`, on the REAL kernel (docs/sim/fem-contact.md;
`kernel/athena_kernel/stress_contact.py`, `fem_contact.py`).

THE TOLERANCES ARE MEASURED (2026-12-23, Linux, gmsh 4.15.2, ccx 2.24, second-order
tetrahedra), steel E 200 GPa, nu 0.3. The Mac's ccx 2.23 gets them WRONG (3736 N on the base for
1000 N on the block), so `contact` is not answered below 2.24 and only that is checked there. A
tolerance here is at least twice the worst of the series in the note.

  HERTZ, a ball of radius 50 on a flat, a quarter of it, the load for a contact radius a:
      a 1, mesh 0.3 and 0.2: peak +0.8, -0.1 %, approach +0.5, +0.3 %
      a 2, mesh 0.5:         peak +0.6 %,       approach +0.9 %          (tol 2.5 %)
      a 4, mesh 0.8:         peak +0.1 %,       approach +2.1 % (4 / 45 is no half space)
    the peak against 3 F / 2 pi a^2, the approach against a^2 / R less what the blocks'
    45 mm leave out of a half space.
  LAME, a ring 10 / 20 on a shaft 5 / 10 pressed by 0.01 mm of radius, plane stress: 60 MPa
    between them, 100 MPa round the bore, whole rings whose meshes do not match, held by
    nothing but each other: growth within 1 %, round the bore within 1.1 %, the mean pressure
    3 to 6 % low, over 2.7 % less area than the whole bore (a surface stress read at nodes).
  BLOCKS, 1000 N down: 200 N across sticks at mu 0.3 (and moves as the bonded block does,
    7 % more), 400 N slides and what catches it carries the rest: 298.5 N of 299.6 N.
  A pair that is pulled apart carries nothing; a gap of 0.01 mm closes and then carries.

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import math
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
# a temporary folder of this module's own, so that another run's solve is not counted
tempfile.tempdir = os.environ["TMPDIR"] = tempfile.mkdtemp(prefix="athena-contact-")

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: the validation case's own number"
MAT = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC, time_limit_s=100)
E, NU, PI = 2e5, 0.3, math.pi


def ask(query, **args):
    reply = K.request("measure", query=query, args={**MAT, **args}, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, tol):
    return got is not None and abs(got / want - 1) <= tol


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def pair(m):
    return (m.get("contact") or [{}])[0]


# ── blocks ──────────────────────────────────────────────────────────────────
section("two blocks: press, stick, slide, part")
fresh()
ok("""
add_body('Base', Part.makeBox(30, 20, 5))
add_body('Top', Part.makeBox(10, 10, 5, V(8, 5, 5)))
add_body('Caught', Part.makeBox(10, 10, 5, V(8, 5, 5)).fuse(Part.makeBox(20, 4, 2, V(18, 8, 7))))
add_body('Low', Part.makeBox(10, 10, 50, V(0, 40, 0)))
add_body('High', Part.makeBox(10, 10, 50, V(0, 40, 50.01)))
add_body('Clip', Part.makeBox(4, 5, 10, V(18, 5, 5)).fuse(Part.makeBox(4, 5, 5, V(18, 5, 5))))
""")
design = fingerprint()
MU = dict(friction=0.3, friction_source=SRC)


def blocks(top, force, contact=None, **more):
    return ask("stress", **{**dict(
        body="Base", bodies=[top], fixed='faces(at="min z")', mesh_mm=2.5,
        loads=[{"faces": f'{top}:faces(at="max z")', "force_n": force}],
        contact=None if contact is None else [dict(
            between=['Base:faces(at="max z")', f'{top}:faces(at="min z")'], **contact)]), **more})


m = blocks("Top", [0, 0, -1000], {})
if not m.get("measured") and "not found" in m.get("summary", ""):
    print("SKIP  the kernel has no working gmsh and ccx: " + m["summary"][:200])
    raise SystemExit(0)
if not m["measured"] and "needs CalculiX" in m["summary"]:
    # the FreeCAD 1.1.4 bundle's ccx 2.23: its answers are wrong, so none is given
    check("a ccx whose contact does not balance is not asked: NOT MEASURED, saying which is needed "
          "and what else there is", "2.24 or newer" in m["summary"] and "AI_CAD_CCX" in m["summary"]
          and "`bolts`" in m["summary"], m["summary"])
    check("and the bonded analysis of the same bodies still answers",
          blocks("Top", [0, 0, -1000])["measured"])
    check("nothing was changed", fingerprint() == design)
    print("SKIP  the validation cases: this ccx is older than 2.24")
    raise SystemExit(report(min_checks=3))
check("held sideways by nothing and pushed straight down: 1000 N over 100 mm2, 10 MPa",
      m["measured"] and near(pair(m)["normal_force_n"], 1000, 1e-3)
      and near(pair(m)["contact_area_mm2"], 100, 1e-3)
      and near(pair(m)["mean_pressure_mpa"], 10, 1e-3), pair(m) or m["summary"])
check("said to be frictionless, and that very weak springs also held it, with their share",
      "frictionless" in m["summary"]
      and any("very weak springs" in a and "% of the load" in a for a in m["assumptions"]))
check("the peak is at the block's sharp edge and is said to grow with the mesh",
      pair(m)["peak_at_rim"] and "at the rim" in m["summary"], m["summary"])
check("the assumptions no longer say there is no contact, and still say no bolt",
      not any(a.startswith("no contact") for a in m["assumptions"])
      and any("no bolt is modelled" in a for a in m["assumptions"]))
m = blocks("Top", [200, 0, -1000], MU)
glued = blocks("Top", [200, 0, -1000])
check("200 N across, under 0.3 x 1000: it sticks, and friction is the 200 N",
      near(pair(m).get("friction_force_n"), 200, 1e-3) and near(pair(m)["friction_used"], 2 / 3, 1e-3),
      pair(m) or m["summary"])
check("stuck it moves nearly as the bonded block does (7 % more: friction gives a little)",
      1.0 < m["max_displacement_mm"] / glued["max_displacement_mm"] < 1.15,
      (m["max_displacement_mm"], glued["max_displacement_mm"]))
m = blocks("Top", [400, 0, -1000], MU)
check("400 N across: it slides away. NOT MEASURED, naming it and the way it goes",
      not m["measured"] and "Top is not held" in m["summary"] and "(1.00, " in m["summary"]
      and "solver_failed" not in m, m["summary"])
CATCH = [{"faces": 'Caught:faces(at="max x")', "directions": "xyz"}]
m = blocks("Caught", [400, 0, -1000], MU, supports=CATCH)
check("caught by a bar it slides until the bar carries the rest: friction at 0.3 of the push",
      m["measured"] and near(pair(m)["friction_force_n"], 0.3 * pair(m)["normal_force_n"], 0.01)
      and near(m["reaction_n"][0], -400, 1e-3), pair(m) or m["summary"])
m = blocks("Caught", [0, 0, 100], MU, supports=CATCH)
check("pulled off its base the pair is open and carries nothing, the bar all of it",
      m["measured"] and not pair(m)["closed"] and pair(m)["normal_force_n"] == 0
      and "is open" in m["summary"] and near(m["reaction_n"][2], -100, 1e-3), pair(m))
m = blocks("Top", [0, 0, 100], MU)
check("pulled off with nothing else to hold it: NOT MEASURED, it comes away",
      not m["measured"] and "comes away" in m["summary"], m["summary"])
COLUMN = dict(body="Low", bodies=["High"], fixed='faces(at="min z")', mesh_mm=4,
              loads=[{"faces": 'High:faces(at="max z")', "force_n": [0, 0, -10000]}],
              probes=[{"point": [5, 45, 100.01]}])
FACES = dict(between=['Low:faces(at="max z")', 'High:faces(at="min z")'])
for more, gap in (({}, 0.01), (dict(gap_mm=0.05, fit_source=SRC), 0.06)):
    m = ask("stress", **COLUMN, contact=[dict(FACES, **more)])
    top = -m["probes"][0]["displacement_mm"][2] if m.get("measured") else None
    check(f"a gap of {gap} mm closes, then F L / A E: the end moves {gap + 0.05:.2f} mm",
          near(top, gap + 0.05, 0.003), top or m["summary"])
check("and with no contact stated the upper column hangs on nothing, as before",
      "touches nothing that is held" in ask("stress", **COLUMN)["summary"])

section("what is not taken, in words")
m = blocks("Top", [0, 0, -1000], {}, bodies=["Top", "Clip"])
check("bodies in contact that a third one bonds together",
      not m["measured"] and "bonded to each other through" in m["summary"], m["summary"])
for query, word in (("modal", "vibration"), ("buckling", "buckling")):
    more = dict(density_g_cm3=7.85, source=SRC) if query == "modal" else dict(
        loads=[{"faces": 'Top:faces(at="max z")', "force_n": [0, 0, -1]}])
    m = ask(query, body="Base", bodies=["Top"], fixed='faces(at="min z")', contact=[dict(
        between=['Base:faces(at="max z")', 'Top:faces(at="min z")'])], **more)
    check(f"{query} is linear and says why it cannot",
          not m["measured"] and f"LINEAR analysis of {word}" in m["summary"], m["summary"])
# The solver always gets at least 2 s, and a fast machine solves the 4 mm mesh in that
# (the release of 2026-12-25 did), so this mesh is one no machine solves in it.
m = ask("stress", **{**COLUMN, "mesh_mm": 1.25, "time_limit_s": 0.6}, contact=[FACES])
check("out of time: NOT MEASURED, and no number",
      not m["measured"] and "time" in m["summary"] and "max_von_mises_mpa" not in m, m["summary"])
m = blocks("Top", [0, 0, -1000], dict(friction=0.2))
check("a friction with no source is used, and the summary says what rests on it",
      m["measured"] and "contact[0].friction" in m["estimates"]
      and "own estimate of contact[0].friction" in m["summary"], m["summary"])
check("the design is as it was", fingerprint() == design)

# ── a press fit ─────────────────────────────────────────────────────────────
section("a ring pressed on a shaft, against Lame")
a, b, c, D = 5.0, 10.0, 20.0, 0.01
fresh()
ok("""
add_body('Shaft', Part.makeCylinder(10, 6).cut(Part.makeCylinder(5, 6)))
ring = Part.makeCylinder(20, 6).cut(Part.makeCylinder(10, 6))
ring.rotate(V(0, 0, 0), V(0, 0, 1), 40)             # so that the two meshes do not match
add_body('Ring', ring)
fat = Part.makeCylinder(10.01, 6).cut(Part.makeCylinder(5, 6))
add_body('Fat', fat)
lug = ring.fuse(Part.makeBox(10, 4, 6, V(19, -2, 0)))
add_body('Lugged', lug)
""")
P_FIT = D / (b / E * ((c * c + b * b) / (c * c - b * b) + NU)
             + b / E * ((b * b + a * a) / (b * b - a * a) - NU))
HOOP = P_FIT * (c * c + b * b) / (c * c - b * b)
GROWTH = P_FIT * b * b * 2 * c / (E * (c * c - b * b))


def fit(ring, shaft, dia, spec, **more):
    return ask("stress", **{**dict(
        body=ring, bodies=[shaft], fixed=[], mesh_mm=3,
        supports=[{"faces": f'{shaft}:faces(at="min z")', "directions": "z"}],
        probes=[{"point": p} for p in ((0, 20, 3), (0, -20, 3), (0, 10.05, 3), (0, -10.05, 3))],
        contact=[dict(between=[f"{ring}:faces(dia=20)", f"{shaft}:faces(dia={dia})"], **spec)]),
        **more})


for name, m in (("stated on faces drawn touching", fit("Ring", "Shaft", 20, dict(
        interference_mm=D, fit_source=SRC))), ("as drawn, 0.01 mm too large", fit("Ring", "Fat", 20.02, {}))):
    if not m.get("measured"):
        check(f"{name}: solved", False, m["summary"])
        continue
    q = m["probes"]
    grown = (q[0]["displacement_mm"][1] - q[1]["displacement_mm"][1]) / 2
    check(f"{name}: the ring grows by {GROWTH * 1000:.2f} um", near(grown, GROWTH, 0.025),
          (grown, GROWTH))
    round_ = (q[2]["s_xx_mpa"] + q[3]["s_xx_mpa"]) / 2
    check(f"{name}: {HOOP:.0f} MPa round the bore", near(round_, HOOP, 0.05), round_)
    check(f"{name}: {P_FIT:.0f} MPa between them, read 3 to 6 % low",
          0.9 * P_FIT < pair(m)["mean_pressure_mpa"] < 1.02 * P_FIT
          and near(pair(m)["contact_area_mm2"], 2 * PI * b * 6, 0.05), pair(m))
GRIP = 0.15 * P_FIT * 2 * PI * b * 6 * b / 29       # the push on the lug that slips it
SLIP = dict(interference_mm=D, fit_source=SRC, friction=0.15, friction_source=SRC)
for share, held in ((0.6, True), (1.5, False)):
    m = fit("Lugged", "Shaft", 20, SLIP, fixed='Shaft:faces(at="min z")', supports=None, probes=None,
            loads=[{"faces": 'Lugged:faces(at="max x")', "force_n": [0, share * GRIP, 0]}])
    check(f"a push on the lug of {share} of what mu p A r holds "
          + ("is held" if held else "turns it on the shaft: NOT MEASURED"),
          m["measured"] == held and (held or "is not held" in m["summary"]
                                   or "slid" in m["summary"]), m["summary"])

# ── Hertz ───────────────────────────────────────────────────────────────────
section("a ball on a flat, against Hertz")
R, SIZE, r = 50.0, 45.0, 2.0
STAR = E / (1 - NU ** 2) / 2
F = 4 * STAR * r ** 3 / (3 * R)
PEAK = 1.5 * F / (PI * r * r)
APPROACH = r * r / R - 2 * F * (1 + NU) * (3 - 2 * NU) / (2 * PI * E * SIZE)
fresh()
ok("""
add_body('Ball', Part.makeSphere(50, V(0, 0, 50)).common(Part.makeBox(45, 45, 45)))
add_body('Flat', Part.makeBox(45, 45, 45, V(0, 0, -45)))
""")
m = ask("stress", body="Ball", bodies=["Flat"], fixed='Flat:faces(at="min z")', mesh_mm=12,
        supports=[{"faces": [f'{n}:faces(at="min {q}")' for n in ("Ball", "Flat")], "directions": q}
                  for q in "xy"], probes=[{"point": [10, 10, 45]}],
        loads=[{"faces": 'Ball:faces(at="max z")', "force_n": [0, 0, -F / 4]}],
        contact=[dict(between=['Ball:faces(kind="sphere")', 'Flat:faces(at="max z")'], mesh_mm=0.5)])
check(f"it touches at one point before it is loaded, and settles: peak {PEAK:.0f} MPa",
      near(pair(m).get("peak_pressure_mpa"), PEAK, 0.025), pair(m) or m["summary"])
check("in the middle, which is a plane of symmetry and not a rim",
      math.dist(pair(m)["peak_pressure_at_mm"], (0, 0, 0)) < 0.3 and not pair(m)["peak_at_rim"])
check(f"the two come {APPROACH:.4f} mm nearer",
      near(-m["probes"][0]["displacement_mm"][2], APPROACH, 0.025), m["probes"][0]["displacement_mm"])
check("over a patch of pi a^2 / 4", near(pair(m)["contact_area_mm2"], PI * r * r / 4, 0.05),
      pair(m)["contact_area_mm2"])
coarse = ask("stress", body="Ball", bodies=["Flat"], fixed='Flat:faces(at="min z")', mesh_mm=12,
             supports=[{"faces": [f'{n}:faces(at="min {q}")' for n in ("Ball", "Flat")],
                        "directions": q} for q in "xy"],
             loads=[{"faces": 'Ball:faces(at="max z")', "force_n": [0, 0, -F / 4]}],
             contact=[dict(between=['Ball:faces(kind="sphere")', 'Flat:faces(at="max z")'],
                           mesh_mm=2)])
check("on a mesh as coarse as the patch the peak is NOT MEASURED; the force still is",
      coarse["measured"] and pair(coarse)["peak_pressure_mpa"] is None
      and "too few" in pair(coarse)["peak_pressure_note"]
      and near(pair(coarse)["normal_force_n"], F / 4, 0.015), pair(coarse) or coarse["summary"])

check("nothing left in the temporary folder",
      not glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))

raise SystemExit(report(min_checks=33))
