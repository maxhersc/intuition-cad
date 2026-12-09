"""`modal`, natural frequencies and mode shapes by CalculiX `*FREQUENCY`, validated
against closed forms on the REAL kernel (SIMULATION_DYNAMICS.md section 6).

THE TOLERANCES ARE MEASURED, NOT CHOSEN. Read off this machine on 2026-12-04 (gmsh
4.15.0, ccx 2.23, second-order tetrahedra), a 200 x 10 x 10 mm steel bar (E 200 GPa,
nu 0.3, 7.85 g/cm3), on meshes of 4, 2.5 and 2 mm:

  CANTILEVER, clamped at x = 0: the first bending frequency against Euler-Bernoulli,
    (1.8751^2 / 2 pi) sqrt(E I / (rho A L^4)) = 203.845 Hz:
        204.030  203.979  203.956 Hz     errors +0.09 %  +0.07 %  +0.05 %  (tolerance 0.2 %)
    The two bending modes of the square section come in a pair (204.0 and 204.0).
  FREE-FREE: the first elastic frequency against Euler-Bernoulli, (4.7300^2 / 2 pi) ...
    = 1297.12 Hz: 1285.73, 1285.69, 1285.68 Hz, errors -0.88 % on all three. That is
    the beam's shear and rotary inertia, which Euler-Bernoulli leaves out: Timoshenko's
    first-order correction, -(1/2)(lambda r / L)^2 (1 + E / (kappa G)) = -0.96 % here,
    puts the FE answer +0.08 % above the corrected one (tolerance 0.2 % against it).
    SIX RIGID-BODY MODES come back at 0 to 0.004 Hz; each is told apart by its SHAPE (a
    translation and a small rotation explain it: `rigid_residual` < 0.05; every elastic
    mode's is above 0.98).

Every deliberate break must move the answer the way the formula says: the modulus
doubled raises every frequency by sqrt 2, the density four times halves it, and the
clamp moved to the other end gives the same frequency.

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import math
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: steel, E 200 GPa, nu 0.3, 7.85 g/cm3 (the validation case's own numbers)"
MAT = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC, density_g_cm3=7.85,
           density_source=SRC)


def ask(query, timeout=600, **args):
    reply = K.request("measure", query=query, args=args, timeout=timeout)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def modal(**args):
    return ask("modal", **{**MAT, **args})[0]


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('add_body("bar", Part.makeBox(200, 10, 10))')
first = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, modes=2)
if not first or not first.get("measured"):
    print("SKIP  the kernel has no working gmsh and ccx: "
          + str((first or {}).get("summary", "no answer"))[:200])
    raise SystemExit(0)

L, B, H, E, RHO, NU = 200.0, 10.0, 10.0, 200_000.0, 7.85e-9, 0.3
I, A = B * H ** 3 / 12.0, B * H
ROOT = math.sqrt(E * I / (RHO * A * L ** 4))
F_CANT = 1.875104 ** 2 / (2 * math.pi) * ROOT                 # 203.845 Hz
F_FREE = 4.730041 ** 2 / (2 * math.pi) * ROOT                 # 1297.12 Hz
R_GYR = math.sqrt(I / A)
TIMO = 1 - 0.5 * (4.730041 * R_GYR / L) ** 2 * (1 + E / ((5 / 6) * E / (2 * (1 + NU))))
F_FREE_T = F_FREE * TIMO                                      # -0.96 %
TOL_CANT, TOL_FREE = 0.002, 0.002

section("the cantilever's first bending frequency, on a three-size mesh series")
series = {}
for h in (4.0, 2.5, 2.0):
    m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=h, modes=3)
    series[h] = m
    f1 = m["modes"][0]["frequency_hz"]
    check(f"{h:g} mm: f1 {f1:.3f} Hz against {F_CANT:.3f} within {100 * TOL_CANT:g} %",
          abs(f1 / F_CANT - 1) <= TOL_CANT, f"{100 * (f1 / F_CANT - 1):+.3f} %")
    check("  ...the square section's two bending modes come as a pair",
          abs(m["modes"][1]["frequency_hz"] / f1 - 1) < 1e-3, m["modes"][1]["frequency_hz"])
    check("  ...a clamped body has no rigid-body mode", m["rigid_body_modes"]["count"] == 0,
          m["rigid_body_modes"])
m = series[4.0]
check("mode 1 moves most at the free end, across the bar",
      m["modes"][0]["moves_most_at_mm"][0] == 200.0 and m["modes"][0]["mostly_along"] in "yz",
      m["modes"][0])
check("the answer carries the mass, the mesh, the inputs with their sources and the assumptions",
      abs(m["mass_g"] - 200 * 10 * 10 * 7.85 / 1000) < 1e-6 and m["mesh"]["solver"] == "ccx"
      and m["inputs"]["E_gpa"]["source"] == SRC and m["inputs"]["density_g_cm3"][0]["source"] == SRC
      and any("mount is softer" in a for a in m["assumptions"]), m.get("mass_g"))
check("the summary names the frequencies and where mode 1 moves",
      m["summary"].startswith("natural frequencies 204") and "moves most" in m["summary"],
      m["summary"])

section("the free-free bar: six rigid-body modes set apart by their shape")
for h in (4.0, 2.5, 2.0):
    m = modal(body="bar", mesh_mm=h, modes=2)
    f1 = m["modes"][0]["frequency_hz"]
    rigid = m["rigid_body_modes"]
    check(f"{h:g} mm: six rigid-body modes, all under 0.01 Hz", rigid["count"] == 6
          and all(abs(f) < 0.01 for f in rigid["frequencies_hz"]), rigid)
    check("  ...the elastic modes' shapes are far from rigid (residual above 0.9)",
          all(r["rigid_residual"] > 0.9 for r in m["modes"]), [r["rigid_residual"] for r in m["modes"]])
    check(f"  ...first elastic {f1:.2f} Hz is within {100 * TOL_FREE:g} % of Timoshenko's "
          f"{F_FREE_T:.2f}", abs(f1 / F_FREE_T - 1) <= TOL_FREE, f"{100 * (f1 / F_FREE_T - 1):+.3f} %")
    check("  ...and NOT within 0.5 % of Euler-Bernoulli alone (the shear and rotary inertia are "
          "really there)", abs(f1 / F_FREE - 1) > 0.005, f"{100 * (f1 / F_FREE - 1):+.3f} %")
check("the answer says how the rigid modes are told apart", "translation plus a small rotation"
      in m["rigid_body_modes"]["told_apart_by"] and "rigid-body modes" in m["summary"], m["summary"])

section("deliberate breaks move the answer as the formula says")
base = series[4.0]["modes"][0]["frequency_hz"]
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=4, modes=1, E_gpa=400)
check("the modulus doubled raises f1 by sqrt 2", abs(m["modes"][0]["frequency_hz"] / base
                                                     - math.sqrt(2)) < 1e-3, m["modes"][0])
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=4, modes=1, density_g_cm3=31.4)
check("the density four times halves it", abs(m["modes"][0]["frequency_hz"] / base - 0.5) < 1e-3,
      m["modes"][0])
m = modal(body="bar", fixed='faces(at="max x")', mesh_mm=4, modes=1)
check("clamped at the other end it is the same frequency, moving most at x = 0",
      abs(m["modes"][0]["frequency_hz"] / base - 1) < 0.005
      and m["modes"][0]["moves_most_at_mm"][0] == 0.0, m["modes"][0])

section("convergence: asked for, the mesh is halved and each frequency's change is said")
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, modes=2, converge=True)
cv = m.get("convergence") or {}
check("two frequencies move under 2 % from 5 to 2.5 mm and say so", cv.get("ran") and cv["converged"]
      and cv["mesh_mm"] == [5.0, 2.5] and len(cv["modes"]) == 2, cv)

section("the harness informs, it does not refuse")
fresh()
ok('add_body("bar", Part.makeBox(200, 10, 10))')
m = ask("modal", body="bar", fixed='faces(at="min x")', E_gpa=200, E_source=SRC, poisson=0.3,
        poisson_source=SRC, mesh_mm=5)[0]
check("no density and no material: NOT MEASURED, saying what to give",
      m["measured"] is False and "needs a density" in m["summary"], m["summary"])
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, density_source="guess", modes=1)
check("a guessed density is SOLVED and named as the caller's own estimate (SOURCES_INFORM.md)",
      m["measured"] and m["density_guessed"] and "own estimate of density_g_cm3" in m["summary"],
      m["summary"])
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, E_source="guess", modes=1)
check("a guessed modulus is SOLVED, named in `estimates` and the summary",
      m["measured"] and m["E_guessed"] and "E_gpa" in m["estimates"]
      and "own estimate of E_gpa" in m["summary"], m["summary"])
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, modes=0)
check("zero modes is NOT MEASURED with the range", m["measured"] is False and "1 to 30" in
      m["summary"], m["summary"])
m = modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, poisson_source="guess", modes=1)
check("a guessed Poisson's ratio is used and said", m["measured"] and m["poisson_guessed"]
      and any("own estimate" in a and "poisson" in a for a in m["assumptions"]), m.get("summary"))
ok('ops.set_material("PLA", ["bar"])')
m = ask("modal", body="bar", fixed='faces(at="min x")', E_gpa=3.5, E_source=SRC, poisson=0.36,
        poisson_source=SRC, mesh_mm=5, modes=1)[0]
check("the body's material density is used when none is stated, said as citing no datasheet",
      m["measured"] and "cites no datasheet" in m["inputs"]["density_g_cm3"][0]["source"]
      and any("cites no datasheet" in w for w in m["warnings"]), m.get("summary"))
m, err = ask("modal", fixed="x")
check("a query missing its body is refused by the door every query shares", m is None and "body" in err, err)

section("it reads and never writes")
before = fingerprint()
state_before = K.request("get_state")["state"]
temp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
modal(body="bar", fixed='faces(at="min x")', mesh_mm=5, modes=1)
modal(body="bar", mesh_mm=5, modes=1)
check("the design's fingerprint is the same after two solves", fingerprint() == before)
check("  ...and so is its timeline",
      K.request("get_state")["state"].get("timeline") == state_before.get("timeline"))
check("  ...and no temporary folder of the solver is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == temp_before)

raise SystemExit(report(min_checks=38))
