"""`beam` and `buckle` through the real kernel's measurement door
(SIMULATION_MACHINES.md, tool 4).

The formulas are tested with no kernel in `test_structural` (the textbook
cases). This module checks only what the kernel adds: the queries are reached
through `measure`, refusals arrive as the kernel's sentences, a named material
supplies a density and nothing else, and no strength value is ever filled in
from a table (none exists).

SKIPS when no kernel is installed.
"""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

SEC = {"rect": [10, 10]}
SRC = "datasheet: textbook steel"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=60)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


section("A beam through the kernel")

fresh()
got, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200,
               source=SRC, load_n=100, yield_mpa=250)
check("the worked example arrives: 0.200 mm, 60 MPa, factor 4.17",
      got and near(got["deflection_mm"], 0.2) and near(got["max_bending_stress_mpa"], 60)
      and near(got["safety_factor"], 250 / 60), got or err)
check("the summary is a sentence with the formula and the source",
      got and "P L^3 / 3 E I" in got["summary"] and SRC in got["summary"], got)
got, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200,
               source=SRC, load_n=100, self_weight=True, material="steel")
check("a named material gives the DENSITY (steel 7.85) for self weight and nothing else",
      got and near(got["inputs"]["self_weight_n_per_mm"], 7.85 / 1000 * 100 / 1000 * 9.80665, 1e-9)
      and got["inputs"]["E_gpa"] == 200 and got["inputs"]["yield_mpa"] is None, got or err)
_, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200,
             source=SRC, load_n=100, self_weight=True, material="unobtainium")
check("an unknown material is refused", "no material matches" in err, err)
_, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200,
             load_n=100)
check("a missing source is refused by the kernel: it is a required argument",
      "needs source" in err, err)
_, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200,
             source="", load_n=100)
check("an empty source is refused with the tags to use", "datasheet" in err and "guess" in err, err)
_, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, load_n=100, source=SRC)
check("a missing modulus is refused (nothing is looked up)", "E_gpa" in err, err)
_, err = ask("beam", case="cantilever_tip", length_mm=100, section=SEC, E_gpa=200, source=SRC,
             load_n=100, material_name="steel")
check("a stray argument is refused with the arguments that exist",
      "no argument" in err and "E_gpa" in err, err)

section("A column through the kernel")

got, err = ask("buckle", length_mm=500, section=SEC, E_gpa=200, source=SRC, yield_mpa=250,
               load_n=3000)
check("Euler's 6579.7 N for the 500 mm bar, 2.19 times 3000 N",
      got and near(got["critical_load_n"], 6579.7362673929, 1e-6)
      and near(got["factor"], 6579.7362673929 / 3000, 1e-9), got or err)
got, err = ask("buckle", length_mm=100, section=SEC, E_gpa=200, source=SRC, yield_mpa=250)
check("a short one is not given a critical load", got and got["critical_load_n"] is None
      and got["euler_valid"] is False, got or err)

section("They touch no design")

fresh()
ok("add_body('Block', Part.makeBox(10, 10, 10))")
before = run("import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, sort_keys=True))")["stdout"]
ask("beam", case="supported_udl", length_mm=100, section=SEC, E_gpa=200, source=SRC, load_n_per_mm=1)
ask("buckle", length_mm=500, section=SEC, E_gpa=200, source=SRC)
after = run("import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, sort_keys=True))")["stdout"]
check("the fingerprint is the same", before == after)
check("and they answer on a design with no body at all (closed form needs none)",
      (fresh() or True) and ask("buckle", length_mm=500, section=SEC, E_gpa=200, source=SRC)[0] is not None)

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=11))
