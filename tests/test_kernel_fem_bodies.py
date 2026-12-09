"""Several bodies BONDED where they touch, in `stress` (and `modal`), on the REAL kernel
(SIMULATION_DYNAMICS.md section 6).

`bodies` names the other bodies; the copies are fragmented together (a general fuse), so
a face two bodies share is ONE face in the file gmsh meshes, and both sides of it get the
same nodes: the bodies are joined exactly there, with no tie tolerance (the note named
CalculiX `*TIE`; a shared-node mesh is the exact bonded answer that a tie approximates,
and needs no tolerance to be chosen). A body that touches none of the others is not
joined, and if nothing holds it the answer is NOT MEASURED, saying so.

THE TOLERANCES ARE MEASURED, NOT CHOSEN (this machine, 2026-12-04, gmsh 4.15.0, ccx 2.23):

  TWO HALVES OF A BAR, 50 + 50 x 10 x 10 mm steel, bonded, clamped at x = 0, 100 N down
    at x = 100, against the WHOLE 100 mm bar solved the same way:
        tip deflection  4 mm: -0.199809 against -0.199796 (+0.007 %)
                        2 mm: -0.200019 against -0.200018 (+0.0005 %)   (tolerance 0.05 %)
        the reaction is the load to the newton's thousandth on both.
  STEEL AND ALUMINIUM, the same bar with its outer half E 70 GPa, nu 0.33: the tip
    deflection of two flexural rigidities in series, F/(3I) [(L^3 - (L-a)^3)/E1 +
    (L-a)^3/E2] plus each segment's shear F a / (kappa G A) = 0.24949 mm: 0.24728 and
    0.24755 mm on 4 and 2 mm meshes, -0.89 % and -0.78 % (the all-steel cantilever reads
    -0.87 % and -0.76 % against its own formula: the clamped root; tolerance 1.5 %).
  MODAL: the bonded halves' first frequency against the whole bar's, 3 mm mesh:
        813.264 against 813.266 Hz (-0.0002 %; tolerance 0.05 %).

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: steel, E 200 GPa, nu 0.3 (the validation case's own numbers)"
ALU = "brief: aluminium, E 70 GPa, nu 0.33 (the validation case's own numbers)"
MAT = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC)
DOWN = [{"faces": 'faces(at="max x")', "force_n": [0, 0, -100]}]
DOWN_B = [{"faces": 'b:faces(at="max x")', "force_n": [0, 0, -100]}]


def ask(query, timeout=600, **args):
    reply = K.request("measure", query=query, args=args, timeout=timeout)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def stress(**args):
    return ask("stress", **{**MAT, **args})[0]


def tip(m, label="tip"):
    return next(p for p in m["probes"] if p["label"] == label)["displacement_mm"][2]


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('add_body("whole", Part.makeBox(100, 10, 10, V(0, 40, 0)))')
ok('add_body("a", Part.makeBox(50, 10, 10))')
ok('add_body("b", Part.makeBox(50, 10, 10, V(50, 0, 0)))')
first = stress(body="whole", fixed='faces(at="min x")', loads=DOWN, mesh_mm=5)
if not first or not first.get("measured"):
    print("SKIP  the kernel has no working gmsh and ccx: "
          + str((first or {}).get("summary", "no answer"))[:200])
    raise SystemExit(0)

section("two bonded halves give the whole bar's answer")
for h in (4.0, 2.0):
    w = stress(body="whole", fixed='faces(at="min x")', loads=DOWN, mesh_mm=h,
               probes=[{"point": [100, 45, 5], "label": "tip"}])
    t = stress(body="a", bodies=["b"], fixed='faces(at="min x")', loads=DOWN_B, mesh_mm=h,
               probes=[{"point": [100, 5, 5], "label": "tip"}])
    err = tip(t) / tip(w) - 1
    check(f"{h:g} mm: tip {tip(t):.6f} against the whole bar's {tip(w):.6f} within 0.05 %",
          abs(err) <= 0.0005, f"{100 * err:+.4f} %")
    check("  ...the reaction is the load", abs(t["reaction_n"][2] - 100) < 1e-3, t["reaction_n"])
check("each body is reported with its own peak and material",
      [r["body"] for r in t["bodies"]] == ["a", "b"] and all(r["meshed"] for r in t["bodies"])
      and t["bodies"][1]["E_gpa"]["source"] == SRC, t["bodies"])
check("the answer says the bodies are bonded where they touch",
      any("BONDED where they touch" in a for a in t["assumptions"]), t["assumptions"])
check("a load on the second body is named `b:faces(...)` and reads the second body's face",
      t["loaded_area_mm2"] == [100.0], t["loaded_area_mm2"])
check("the peak's face names its body", t["max_von_mises_face"].get("body") == "a",
      t["max_von_mises_face"])

section("steel and aluminium bonded: two flexural rigidities in series")
L, A_LEN, I, AREA, F = 100.0, 50.0, 10 * 10 ** 3 / 12.0, 100.0, 100.0
E1, E2, NU1, NU2 = 200_000.0, 70_000.0, 0.3, 0.33
G1, G2 = E1 / (2 * (1 + NU1)), E2 / (2 * (1 + NU2))
BEND = F / (3 * I) * ((L ** 3 - (L - A_LEN) ** 3) / E1 + (L - A_LEN) ** 3 / E2)
SHEAR = F * A_LEN / (5 / 6 * G1 * AREA) + F * (L - A_LEN) / (5 / 6 * G2 * AREA)
mixed = {}
for h in (4.0, 2.0):
    m = stress(body="a", bodies=["b"], fixed='faces(at="min x")', loads=DOWN_B, mesh_mm=h,
               probes=[{"point": [100, 5, 5], "label": "tip"}],
               materials={"b": {"E_gpa": 70, "poisson": 0.33, "source": ALU}})
    mixed[h] = m
    err = abs(tip(m)) / (BEND + SHEAR) - 1
    # measured: 4 mm -0.89 %, 2 mm -0.78 % (the steel cantilever alone reads -0.87 %, -0.76 %)
    check(f"{h:g} mm: tip {abs(tip(m)):.5f} against bending plus shear {BEND + SHEAR:.5f} within 1.5 %",
          abs(err) <= 0.015, f"{100 * err:+.3f} %")
check("the aluminium half is reported with its own modulus and source",
      mixed[4.0]["bodies"][1]["E_gpa"] == {"value": 70.0, "source": ALU}, mixed[4.0]["bodies"])
check("the softer outer half bends it more than an all-steel bar",
      abs(tip(mixed[4.0])) > 0.24, tip(mixed[4.0]))

section("modal: the bonded halves vibrate as the whole bar")
SM = dict(density_g_cm3=7.85, density_source=SRC)
fw = ask("modal", body="whole", fixed='faces(at="min x")', mesh_mm=3, modes=1, **MAT, **SM)[0]
fb = ask("modal", body="a", bodies=["b"], fixed='faces(at="min x")', mesh_mm=3, modes=1, **MAT,
         **SM)[0]
err = fb["first_frequency_hz"] / fw["first_frequency_hz"] - 1
check(f"first frequency {fb['first_frequency_hz']} against the whole bar's "
      f"{fw['first_frequency_hz']} within 0.05 %", abs(err) <= 0.0005, f"{100 * err:+.4f} %")
check("  ...and the mass is both halves'", abs(fb["mass_g"] - fw["mass_g"]) < 1e-6,
      (fb["mass_g"], fw["mass_g"]))

section("what is not joined, and what overlaps, is said")
ok('add_body("c", Part.makeBox(50, 10, 10, V(51, 0, 0)))')
m = stress(body="a", bodies=["c"], fixed='faces(at="min x")', mesh_mm=4,
           loads=[{"faces": 'c:faces(at="max x")', "force_n": [0, 0, -100]}])
check("a body 1 mm away is not joined: NOT MEASURED, naming it and saying why",
      m["measured"] is False and "c touches nothing that is held" in m["summary"]
      and "bonded only where they touch" in m["summary"], m["summary"])
ok('add_body("d", Part.makeBox(52, 10, 10, V(48, 0, 0)))')
m = stress(body="a", bodies=["d"], fixed='faces(at="min x")', mesh_mm=4,
           loads=[{"faces": 'd:faces(at="max x")', "force_n": [0, 0, -100]}])
check("two bodies that overlap are solved, and the overlap is said (meshed once, as the "
      "first body's material)", m["measured"]
      and any("overlap by 200 mm3" in w for w in m["warnings"]), m.get("warnings"))
m = stress(body="a", bodies=["b"], fixed='faces(at="min x")', mesh_mm=4,
           loads=[{"faces": 'zz:faces(at="max x")', "force_n": [0, 0, -1]}])
check("a selector naming a body that is not analysed is NOT MEASURED, listing the bodies",
      m["measured"] is False and "'zz'" in m["summary"] and "['a', 'b']" in m["summary"], m["summary"])
m = stress(body="a", bodies=["b"], fixed='faces(at="min x")', mesh_mm=4, loads=DOWN_B,
           materials={"q": {"E_gpa": 1, "source": ALU}})
check("`materials` for a body not analysed is NOT MEASURED", m["measured"] is False
      and "'q'" in m["summary"], m["summary"])
m = stress(body="a", bodies=["b"], fixed='faces(at="min x")', mesh_mm=4, loads=DOWN_B,
           materials={"b": {"E_gpa": 70, "poisson": 0.33}})
check("a body's modulus with no source is SOLVED, the body's figures named as the caller's estimate",
      m["measured"] and "materials[b].E_gpa" in m["estimates"] and "materials[b].E_gpa" in m["summary"],
      m.get("summary"))
m, err = ask("stress", body="a", bodies=["nope"], fixed='faces(at="min x")', loads=DOWN, **MAT)
check("a body that does not exist is NOT MEASURED, listing what does",
      m is not None and m["measured"] is False and "nope" in m["summary"], (m or {}).get("summary", err))

section("it reads and never writes")
before = fingerprint()
temp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
stress(body="a", bodies=["b"], fixed='faces(at="min x")', loads=DOWN_B, mesh_mm=5)
check("the design's fingerprint is the same after a bonded solve (the fuse was of copies)",
      fingerprint() == before)
check("  ...and no temporary folder of the solver is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == temp_before)

raise SystemExit(report(min_checks=22))
