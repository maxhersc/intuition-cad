"""A PRINTED body in `stress`: stiffer and stronger along its layers than across them
(`print_frame`, `*ELASTIC, TYPE=ENGINEERING CONSTANTS` in the print frame; SIMULATION_DYNAMICS.md
section 6), on the REAL kernel.

The caller states the build axis (the direction the layers stack in), the modulus across
the layers and the interlayer strength, each with its source; `E_gpa` is the modulus along
the layers and `yield_mpa` the strength along them. The answer gives the TENSION ACROSS the
layers (n.S.n, which pulls layers apart) apart from the stress WITHIN them (von Mises of the
in-plane part), and says against which strength each was judged.

KNOWN ANSWER: a 100 x 10 x 10 mm bar pulled along x by 1000 N (10 MPa) stretches by F L /
(A E) with the modulus of the direction it is pulled in. Measured here on 2026-12-04 (gmsh
4.15.0, ccx 2.23, 4 and 2 mm meshes), E along 3.5 GPa, across 2.0 GPa, nu 0.35:

  layers stacked along z (pulled ALONG the layers): 0.28571 mm expected;
        0.28471 / 0.28477 mm, -0.35 % / -0.33 % (the clamped root, as for the isotropic
        bar's -0.34 %)
  layers stacked along x (pulled ACROSS the layers): 0.5 mm expected;
        0.49888 / 0.49899 mm, -0.22 % / -0.20 %
  (tolerance 0.6 %, the isotropic tension test's)

  the tension across the layers in the middle of the bar: 10 MPa when pulled across them,
  0 when pulled along them; the stress within the layers the other way about.

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

SRC = "datasheet: the person's PETG, printed, p.2 (the validation case's own numbers)"
MAT = dict(E_gpa=3.5, E_source=SRC, poisson=0.35, poisson_source=SRC, yield_mpa=40,
           yield_source=SRC)
PULL = [{"faces": 'faces(at="max x")', "force_n": [1000, 0, 0]}]
PROBES = [{"point": [100, 5, 5], "label": "tip"}, {"point": [50, 5, 5], "label": "middle"}]


def frame(axis, **more):
    return {"build_axis": axis, "E_across_gpa": 2.0, "E_across_source": SRC,
            "interlayer_mpa": 20, "interlayer_source": SRC, **more}


def ask(query, timeout=600, **args):
    reply = K.request("measure", query=query, args=args, timeout=timeout)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def stress(**args):
    return ask("stress", **{**MAT, **args})[0]


def probe(m, label):
    return next(p for p in m["probes"] if p["label"] == label)


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('add_body("bar", Part.makeBox(100, 10, 10))')
first = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5)
if not first or not first.get("measured"):
    print("SKIP  the kernel has no working gmsh and ccx: "
          + str((first or {}).get("summary", "no answer"))[:200])
    raise SystemExit(0)

section("a bar pulled along and across its layers returns each stated modulus")
ALONG, ACROSS = 1000 * 100 / (100 * 3500.0), 1000 * 100 / (100 * 2000.0)
runs = {}
for h in (4.0, 2.0):
    for axis, expected, name in (("z", ALONG, "along"), ("x", ACROSS, "across")):
        m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=h, probes=PROBES,
                   print_frame=frame(axis))
        runs[(h, name)] = m
        got = probe(m, "tip")["displacement_mm"][0]
        err = got / expected - 1
        check(f"{h:g} mm, pulled {name} the layers: stretch {got:.5f} mm against "
              f"{expected:.5f} within 0.6 %", abs(err) <= 0.006, f"{100 * err:+.3f} %")
m_along, m_across = runs[(4.0, "along")], runs[(4.0, "across")]
pa, pc = m_along["print"], m_across["print"]
check("pulled ACROSS the layers: 10 MPa of tension across them away from the ends",
      abs(pc["across_layers"]["tension_across_layers"]["away_from_constraints_mpa"] - 10) < 0.2,
      pc["across_layers"]["tension_across_layers"])
check("pulled ALONG the layers: none across them, 10 MPa within them",
      pa["across_layers"]["tension_across_layers"]["away_from_constraints_mpa"] < 0.2
      and abs(pa["along_layers"]["away_from_constraints_mpa"] - 10) < 0.2, pa)
check("the tension across is judged against the INTERLAYER strength, and says so",
      pc["across_layers"]["judged_against"] == {"interlayer_mpa": 20.0, "source": SRC,
                                                "guessed": False}
      and abs(pc["across_layers"]["safety_factor_away_from_constraints"] - 2.0) < 0.05, pc["across_layers"])
check("the stress within the layers is judged against `yield_mpa`, and says so",
      pa["along_layers"]["judged_against"]["yield_mpa"] == 40.0
      and abs(pa["along_layers"]["safety_factor_away_from_constraints"] - 4.0) < 0.1, pa["along_layers"])
check("the shear on the layers is reported and judged against nothing",
      "shear_on_layers" in pc["across_layers"]
      and any("judged against nothing" in a for a in m_across["assumptions"]), m_across["assumptions"])
check("the summary names both, and the interlayer strength",
      "across the layers" in m_across["summary"] and "interlayer strength 20" in m_across["summary"]
      and "within the layers" in m_across["summary"], m_across["summary"])
check("the assumptions say orthotropic, and that the shear modulus was calculated",
      any(a.startswith("orthotropic print") for a in m_across["assumptions"])
      and any("shear modulus across the layers is calculated" in a for a in m_across["assumptions"])
      and not any("the material is isotropic" in a for a in m_across["assumptions"]),
      m_across["assumptions"])
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=4, probes=PROBES,
           print_frame=frame([1, 0, 0]))
check("a build axis given as a vector is the same as its letter",
      abs(probe(m, "tip")["displacement_mm"][0] / probe(m_across, "tip")["displacement_mm"][0] - 1)
      < 1e-6, probe(m, "tip"))
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=4, probes=PROBES,
           print_frame=frame("y"))
check("layers stacked along y, pulled along x: along the layers again",
      abs(probe(m, "tip")["displacement_mm"][0] / probe(m_along, "tip")["displacement_mm"][0] - 1)
      < 1e-3, probe(m, "tip"))

section("the harness informs, it does not refuse")
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame={"build_axis": "z", "E_across_gpa": 2.0})
check("a modulus across with no source: SOLVED, named as the caller's own estimate",
      m["measured"] and "print_frame.E_across_gpa" in m["estimates"], m.get("summary"))
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame={"build_axis": "z", "E_across_gpa": 2.0, "E_across_source": "guess"})
check("a guessed modulus across: SOLVED, its source shown in the answer",
      m["measured"] and m["print"]["E_across_gpa"]["source"].startswith("guess")
      and "print_frame.E_across_gpa" in m["summary"], m.get("summary"))
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame={"build_axis": "z", "E_across_gpa": 2.0, "E_across_source": SRC})
check("no interlayer strength: measured, the layers' bond NOT MEASURED in words",
      m["measured"] and m["print"]["across_layers"]["judged_against"] is None
      and "NOT MEASURED" in m["print"]["across_layers"]["safety_factor_note"], m.get("summary"))
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame=frame("z", interlayer_source=None))
check("an interlayer strength with no source is USED: judged across, marked guessed",
      m["measured"] and m["print"]["across_layers"]["judged_against"]["guessed"]
      and m["print"]["across_layers"]["safety_factor"] is not None, m.get("summary"))
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame=frame("w"))
check("a build axis that is not x, y, z or a vector: NOT MEASURED", m["measured"] is False
      and "build_axis" in m["summary"], m["summary"])
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame=frame("z", infill=20))
check("a field print_frame does not have: NOT MEASURED, listing its fields",
      m["measured"] is False and "'infill'" in m["summary"] and "interlayer_mpa" in m["summary"],
      m["summary"])
m = stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5,
           print_frame=frame("z", G_across_gpa=0.8, G_across_source=SRC))
check("a stated shear modulus across is used, with its source",
      m["measured"] and m["print"]["G_across_gpa"] == {"value": 0.8, "source": SRC}
      and not any("is calculated" in a for a in m["assumptions"]), m.get("summary"))

section("modal reads the print frame too")
SM = dict(density_g_cm3=1.27, density_source=SRC)
ELASTIC = {k: v for k, v in MAT.items() if not k.startswith("yield")}
iso = ask("modal", body="bar", fixed='faces(at="min x")', mesh_mm=4, modes=1, **ELASTIC, **SM)[0]
soft = ask("modal", body="bar", fixed='faces(at="min x")', mesh_mm=4, modes=1, **ELASTIC, **SM,
           print_frame=frame("x"))[0]
check("layers across the bar's length lower its bending frequency (softer along the axis)",
      soft["first_frequency_hz"] < iso["first_frequency_hz"] * 0.85,
      (soft["first_frequency_hz"], iso["first_frequency_hz"]))

section("it reads and never writes")
before = fingerprint()
temp_before = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
stress(body="bar", fixed='faces(at="min x")', loads=PULL, mesh_mm=5, print_frame=frame("x"))
check("the design's fingerprint is the same after a solve", fingerprint() == before)
check("  ...and no temporary folder of the solver is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == temp_before)

raise SystemExit(report(min_checks=23))
