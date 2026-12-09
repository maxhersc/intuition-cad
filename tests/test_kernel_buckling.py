"""`buckling`, linear buckling factors by CalculiX `*BUCKLE`, validated against Euler's
load (`structural.buckle`, the `buckle` query) on the REAL kernel (SIMULATION_DYNAMICS.md
section 6).

THE TOLERANCES ARE MEASURED, NOT CHOSEN. Read off this machine on 2026-12-04 (gmsh
4.15.0, ccx 2.23, second-order tetrahedra), steel bars 10 x 10 mm (E 200 GPa, nu 0.3):

  FIXED-FREE, 200 mm, clamped at x = 0 and pushed at x = 200: Euler pi^2 E I / (2L)^2
    = 10 280.8 N; on 4, 2.5, 2 mm meshes 10 289, 10 287, 10 286 N:
        +0.08 %  +0.06 %  +0.05 %                                       (tolerance 0.2 %)
  PINNED-PINNED, modelled as its half by symmetry (a full column held in y and z at both
    ends has no axial support): the end x = 0 held in y and z and pushed, the middle
    x = half held in x only. Euler pi^2 E I / L^2 for the full length L:
        L = 200 (L/h 20): 40 457, 40 473, 40 482 N against 41 123: -1.62 %, -1.58 %, -1.56 %
        L = 400 (L/h 40), 3 mm mesh: 10 219 N against 10 281: -0.60 %
        L = 800 (L/h 80), 3 mm mesh:  2 564 N against  2 570: -0.25 %
    The error falls with slenderness: it is the solid's shear and its loaded end, which a
    beam formula leaves out (Engesser's shear correction alone is -0.64 % at L/h 20). The
    tolerance is 2 % at L/h 20 and 1 % at L/h 40, and the test demands the trend.

A LOAD PAST THE CRITICAL ONE. Asked directly, ccx 2.23's eigen-solver (which shifts about a
factor of 1) returned the THIRD mode (3.47) for a column loaded to 2.4 times its critical
load and missed the first (0.41); at a load a million times too small it was 40 % off. So
`fem.solve_buckling_scaled` locates the critical load at a 1 N reference and solves again
at half of it; a column loaded to twice its critical load must come back with a factor of
0.51, saying it is below 1.

Breaks: the load doubled halves the factor and leaves the critical load where it was; the
modulus doubled doubles it; the clamp on the loaded face (both ends fixed, nothing free
to buckle in the first mode at that load) changes the answer. Nothing holds it, no load,
nothing holds it and no load: NOT MEASURED in words; a guessed modulus is solved and
named as the caller's own estimate (SOURCES_INFORM.md).

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "brief: steel, E 200 GPa, nu 0.3 (the validation case's own numbers)"
MAT = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC)
PUSH_TIP = [{"faces": 'faces(at="max x")', "force_n": [-1000, 0, 0]}]


def ask(query, timeout=600, **args):
    reply = K.request("measure", query=query, args=args, timeout=timeout)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def buckling(**args):
    return ask("buckling", **{**MAT, **args})[0]


def euler(length, end):
    return ask("buckle", length_mm=length, section={"rect": [10, 10]}, E_gpa=200, source=SRC,
               end=end)[0]["euler_load_n"]


def half_pinned(name, h):
    return buckling(body=name, fixed=[], mesh_mm=h, modes=2,
                    supports=[{"faces": 'faces(at="min x")', "directions": "yz"},
                              {"faces": 'faces(at="max x")', "directions": "x"}],
                    loads=[{"faces": 'faces(at="min x")', "force_n": [1000, 0, 0]}])


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('add_body("col", Part.makeBox(200, 10, 10))')
first = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=5, modes=1)
if not first or not first.get("measured"):
    print("SKIP  the kernel has no working gmsh and ccx: "
          + str((first or {}).get("summary", "no answer"))[:200])
    raise SystemExit(0)

section("a fixed-free column against Euler, on a three-size mesh series")
P_FF = euler(200, "fixed_free")
check("Euler's fixed-free load from the `buckle` query is pi^2 E I / (2L)^2",
      abs(P_FF - 10280.84) < 0.1, P_FF)
series = {}
for h in (4.0, 2.5, 2.0):
    m = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=h, modes=2)
    series[h] = m
    check(f"{h:g} mm: critical load {m['critical_load_n']:.0f} N within 0.2 % of Euler's {P_FF:.0f}",
          abs(m["critical_load_n"] / P_FF - 1) <= 0.002, f"{100 * (m['critical_load_n'] / P_FF - 1):+.3f} %")
    check("  ...the factor is the critical load over the 1000 N stated",
          abs(m["load_factor"] * 1000 - m["critical_load_n"]) < 0.01, m["load_factor"])
m = series[4.0]
check("the buckling mode moves most at the free end, ACROSS the column (not along it: the "
      "static compression is not a mode)",
      m["modes"][0]["moves_most_at_mm"][0] == 200.0 and m["modes"][0]["mostly_along"] in "yz",
      m["modes"][0])
check("the square section's two buckling modes come as a pair",
      abs(m["modes"][1]["factor"] / m["modes"][0]["factor"] - 1) < 1e-3, m["modes"])
check("the answer says the factor is an upper bound (perfect and elastic)",
      "upper bound" in m["summary"] and any("PERFECT" in a for a in m["assumptions"])
      and any("yield" in a for a in m["assumptions"]), m["summary"])

section("a pinned column, as its half by symmetry, against Euler")
fresh()
ok('add_body("h100", Part.makeBox(100, 10, 10))')
ok('add_body("h200", Part.makeBox(200, 10, 10, V(0, 30, 0)))')
P_PP = euler(200, "pinned")
check("Euler's pinned load for the full 200 mm is pi^2 E I / L^2", abs(P_PP - 41123.35) < 0.1, P_PP)
for h in (4.0, 2.5, 2.0):
    m = half_pinned("h100", h)
    err = m["critical_load_n"] / P_PP - 1
    check(f"L/h 20, {h:g} mm: {m['critical_load_n']:.0f} N within 2 % of Euler", abs(err) <= 0.02,
          f"{100 * err:+.3f} %")
check("  ...the half model buckles most at its middle (x = 100), across it",
      m["modes"][0]["moves_most_at_mm"][0] == 100.0 and m["modes"][0]["mostly_along"] in "yz",
      m["modes"][0])
m40 = half_pinned("h200", 3.0)
err40 = m40["critical_load_n"] / euler(400, "pinned") - 1
check(f"L/h 40: {m40['critical_load_n']:.0f} N within 1 % of Euler", abs(err40) <= 0.01,
      f"{100 * err40:+.3f} %")
check("  ...and closer than at L/h 20 (the solid's shear and end fall away with slenderness)",
      abs(err40) < abs(err), (err40, err))
check("the answer says a support holds only the directions it names",
      m40["measured"] and any("buckl" in a.lower() for a in m40["assumptions"]), m40["assumptions"])

section("deliberate breaks")
fresh()
ok('add_body("col", Part.makeBox(200, 10, 10))')
base = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=4, modes=1)
m = buckling(body="col", fixed='faces(at="min x")', mesh_mm=4, modes=1,
             loads=[{"faces": 'faces(at="max x")', "force_n": [-2000, 0, 0]}])
check("the load doubled halves the factor and leaves the critical load where it was",
      abs(m["load_factor"] * 2 / base["load_factor"] - 1) < 1e-4
      and abs(m["critical_load_n"] / base["critical_load_n"] - 1) < 1e-4, (m["load_factor"], base["load_factor"]))
m = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=4, modes=1, E_gpa=400)
check("the modulus doubled doubles the factor", abs(m["load_factor"] / base["load_factor"] - 2) < 1e-3,
      m["load_factor"])
m = buckling(body="col", fixed='faces(at="min x")', mesh_mm=4, modes=2,
             loads=[{"faces": 'faces(at="max x")', "force_n": [1000, 0, 0]}])
check("a PULL has no positive factor in its lowest modes, or its first is the push's reversed",
      m["measured"] and (m["load_factor"] is None or any("REVERSED" in w for w in m["warnings"])),
      m.get("summary"))
m = buckling(body="col", fixed='faces(at="min x")', mesh_mm=4, modes=1,
             loads=[{"faces": 'faces(at="max x")', "force_n": [-20000, 0, 0]}])
check("a load past the critical one says the factor is below 1",
      m["load_factor"] < 1 and any("below 1" in w for w in m["warnings"]), m["warnings"])

section("the harness informs, it does not refuse")
m = buckling(body="col", fixed=[], loads=PUSH_TIP, mesh_mm=5)
check("nothing holds it: NOT MEASURED", m["measured"] is False and "nothing holds" in m["summary"],
      m["summary"])
m = buckling(body="col", fixed='faces(at="min x")', mesh_mm=5)
check("no loads: NOT MEASURED, saying the factor multiplies them",
      m["measured"] is False and "needs `loads`" in m["summary"], m["summary"])
m = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=5, E_source="guess")
check("a guessed modulus: SOLVED, named as the caller's own estimate",
      m["measured"] and m["E_guessed"] and "own estimate of E_gpa" in m["summary"], m["summary"])
m = buckling(body="col", fixed='faces(at="min x")', mesh_mm=5,
             loads=[{"faces": 'faces(at="max x")', "at": [200, 5, 5], "force_n": [-1, 0, 0]}])
check("a point load: NOT MEASURED, as for stress", m["measured"] is False and "POINT" in m["summary"],
      m["summary"])
m = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=5, modes=1,
             supports=[{"faces": 'faces(at="max x")', "directions": "q"}])
check("a support with a direction that is not x, y or z: NOT MEASURED in words",
      m["measured"] is False and "directions" in m["summary"], m["summary"])

section("convergence, and it reads and never writes")
m = buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=5, modes=1, converge=True)
check("asked for, the factor's change from 5 to 2.5 mm is said and under 2 %",
      m["convergence"]["ran"] and m["convergence"]["converged"], m["convergence"])
before = fingerprint()
temp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
buckling(body="col", fixed='faces(at="min x")', loads=PUSH_TIP, mesh_mm=5, modes=1)
check("the design's fingerprint is the same after a solve", fingerprint() == before)
check("  ...and no temporary folder of the solver is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == temp_before)

raise SystemExit(report(min_checks=30))
