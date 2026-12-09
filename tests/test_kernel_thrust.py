"""`simulate("thrust")` on the real kernel (SIMULATION_DYNAMICS.md section 5, tier A).

The plate of `_aero_fixture.py` (steel, 157 g) with a motor at each corner and the
table 0 / 50 / 100 throttle -> 0 / 50 / 150 g at 0 / 2 / 8 A. By hand:

    full thrust      4 x 150 g = 600 g-force = 5.88399 N; thrust-to-weight 600 / 157
    hover            157 / 4 = 39.25 g each = throttle 39.25; 4 x 1.57 = 6.28 A
    ideal power      4 x T^1.5 / sqrt(2 x 1.2 x pi x 0.0635^2), T = 0.03925 x 9.80665 N

What the tests exist to keep true: the hover setting is read back from the table and
never extrapolated; an incomplete mass makes thrust-to-weight an UPPER bound; each
motor's force is where it acts, moving with its body; nothing is written.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _aero_fixture import CORNERS, M_PLATE, M_POD, PLATE, POD, TABLE  # noqa: E402
from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

G = 9.80665


def ask(**args):
    reply = K.request("measure", query="thrust", args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-4):
    return a is not None and abs(a - b) <= tol


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


section("four motors under a plate that weighs 157 g")
fresh()
ok(PLATE)
before = fingerprint()
got, why = ask(motors=CORNERS, table=TABLE, setting=75, air_density_kg_m3=1.2,
               air_density_source="measured: the bench")
check("it answers", got is not None and got["measured"], why or got)
check("the weight is the plate's", near(got["mass_g"], M_PLATE) and got["complete"])
check("full thrust is the table's top row", near(got["highest"]["total_thrust_n"], 0.6 * G))
check("thrust-to-weight is 600 / 157", near(got["thrust_to_weight"], 600 / 157)
      and got["thrust_to_weight_is"] == "measured", got["thrust_to_weight"])
hover = got["hover"]
check("hover throttle read back", near(hover["setting"], 39.25) and hover["status"] == "measured",
      hover)
check("hover current interpolated", near(hover["total_current_a"], 6.28), hover["total_current_a"])
one = hover["motors"][0]
check("each motor's force and where it acts",
      one["at_mm"] == [45.0, 45.0, 2.0] and near(one["force_n"][2], 0.03925 * G)
      and near(one["force_n"][0], 0) and one["body"] == "Plate", one)
check("four corners hover level", all(near(c, 0, 1e-6) for c in hover["moment_about_com_nm"])
      and "sideways" not in got["summary"])
ideal = 4 * (0.03925 * G) ** 1.5 / math.sqrt(2 * 1.2 * math.pi * 0.0635 ** 2)
check("momentum theory's ideal power, labelled a bound",
      near(hover["ideal_power_w"], ideal) and hover["ideal_power_is"] == "lower bound"
      and "LOWER BOUND" in got["summary"], hover.get("ideal_power_w"))
check("against the table's own input power", near(hover["electrical_power_w"], 11.1 * 6.28, 1e-3))
check("a stated setting", near(got["at_setting"]["total_thrust_n"], 0.4 * G)
      and near(got["at_setting"]["total_current_a"], 20), got["at_setting"])
check("nothing was guessed", got["guessed"] == [] and got["warnings"] == [], got["warnings"])
check("reading changed nothing", fingerprint() == before)

section("never extrapolated")
got, _ = ask(motors=CORNERS, table=TABLE, setting=101)
check("a setting past the table is NOT MEASURED",
      got["at_setting"]["status"] == "NOT MEASURED" and "outside the table" in got["summary"])
check("and no ideal power without an air density", "air_density_kg_m3" in got["summary"]
      and "ideal_power_w" not in got["hover"])
got, _ = ask(motors=CORNERS[:1], table=TABLE)
check("one motor cannot lift it: no hover, said with the numbers",
      got["hover"]["status"] == "NOT MEASURED" and "no setting" in got["hover"]["reason"]
      and got["thrust_to_weight"] < 1, got["hover"])
got, _ = ask(motors=CORNERS[:2], table=TABLE)
check("two motors on one side would not hover still",
      abs(got["hover"]["moment_about_com_nm"][0]) > 1e-3 and "would not hover still" in got["summary"])

section("guesses, missing masses, bad input")
got, _ = ask(motors=CORNERS, table={"rows": TABLE["rows"]},
             extra=[{"name": "battery", "mass_g": 43, "source": "guess", "at": [0, 0, 5]}])
check("an unsourced table and a guessed mass are named",
      "the thrust table of m1" in got["guessed"] and "battery" in got["guessed"]
      and "own estimate" in got["summary"], got["guessed"])
check("the extra mass is carried", near(got["mass_g"], 200) and near(got["hover"]["setting"], 50))
ok("add_body('Blob', Part.makeBox(5, 5, 5, V(0, 0, 10)))")
got, _ = ask(motors=CORNERS, table=TABLE)
check("a body with no mass: thrust-to-weight is an UPPER bound",
      got["complete"] is False and got["thrust_to_weight_is"] == "upper bound"
      and "UPPER BOUND" in got["summary"], got["summary"])
check("and hover is a lower bound", got["hover"]["status"] == "lower bound")
got, why = ask(motors=[{"body": "Nope", "at": [0, 0, 0], "axis": [0, 0, 1]}], table=TABLE)
check("an unknown body is NOT MEASURED, naming the bodies",
      got["measured"] is False and "Plate" in got["summary"], got or why)
got, _ = ask(motors=CORNERS)
check("no table is NOT MEASURED", got["measured"] is False and "table" in got["summary"])
got, _ = ask(motors=[dict(CORNERS[0], at=[45, 45, 30])], table=TABLE)
check("a motor placed off its body is said", any("mm from its body" in w for w in got["warnings"]))

section("a motor moves with its body")
fresh()
ok(POD)
tilted = [{"name": "pod", "body": "Pod", "at": [62, 0, 4], "axis": [0, 0, 1],
           "faces": "faces(+z)"}]
got, why = ask(motors=tilted, table=TABLE, pose={"Tilt": 60})
row = got["highest"]["motors"][0] if got else {}
full = 0.15 * G
check("its force turns with the joint", got is not None and near(row["force_n"][2], full / 2)
      and near(row["force_n"][0], full * math.sqrt(3) / 2), row or why)
check("its place turns too", near(row["at_mm"][0], 62 + 2 * math.sqrt(3) / 2)
      and near(row["at_mm"][2], 3.0), row.get("at_mm"))
check("the stress load stays in the body as built",
      row["stress_load"] == {"faces": "faces(+z)", "force_n": [0.0, 0.0, round(full, 6)]}, row)
check("upward thrust over the weight of both bodies",
      near(got["thrust_to_weight"], 0.5 * 150 / (M_PLATE + M_POD)), got["thrust_to_weight"])

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=27))
