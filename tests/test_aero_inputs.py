"""The arithmetic of `thrust`, with no kernel (SIMULATION_DYNAMICS.md section 5).

Known answers, by hand. A table of throttle 0 / 50 / 100 giving 0 / 50 / 150
grams-force at 0 / 2 / 8 A: four such motors hold 157 g at throttle
157 / 4 = 39.25, drawing 4 x 39.25 / 50 x 2 = 6.28 A. Momentum theory's ideal
hover power for a thrust T on a disc of area A is T^1.5 / sqrt(2 rho A).

What the tests exist to keep true:

* NOTHING IS EXTRAPOLATED: outside the table, or past its rows, is no number.
* A NUMBER WITH NO SOURCE IS KEPT AS A GUESS.
* A TABLE THAT CANNOT BE READ IS NOT MEASURED, saying which row.
"""
import importlib
import math
import sys
import types

from _harness import ROOT, check, report, section

_pure = types.ModuleType("athena_pure")
_pure.__path__ = [str(ROOT / "kernel" / "athena_kernel")]
sys.modules["athena_pure"] = _pure
A = importlib.import_module("athena_pure.aero_inputs")

G = 9.80665


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) <= tol


def why(fn, *args):
    try:
        fn(*args)
    except A.NotMeasured as exc:
        return str(exc)
    return ""


ROWS = [{"throttle": 100, "thrust_g": 150, "current_a": 8},
        {"throttle": 0, "thrust_g": 0, "current_a": 0},
        {"throttle": 50, "thrust_g": 50, "current_a": 2}]
T = A.read_table({"rows": ROWS, "source": "datasheet: motor page", "voltage_v": 11.1}, "table")

section("reading a table")
check("rows are sorted and in newtons",
      [r["x"] for r in T["rows"]] == [0, 50, 100] and near(T["rows"][1]["thrust_n"], 0.05 * G))
check("its source is kept", T["tag"] == "datasheet" and T["against"] == "throttle")
newtons = A.read_table({"rows": [{"rpm": 1000, "thrust_n": 2}], "source": "measured: bench"}, "t")
check("newtons and rpm are read", newtons["against"] == "rpm" and newtons["rows"][0]["thrust_n"] == 2)
check("no source is a guess", A.read_table({"rows": ROWS}, "t")["tag"] == "guess")
check("an untagged source is a guess that keeps the words",
      A.read_table({"rows": ROWS, "source": "a forum"}, "t")["source"] == "guess: a forum")
for bad, word in (({"rows": []}, "rows"),
                  ({"rows": [{"thrust_g": 1}]}, "throttle or rpm"),
                  ({"rows": [{"throttle": 1}]}, "thrust_g"),
                  ({"rows": [{"throttle": 1, "thrust_g": 1, "thrust_n": 1}]}, "exactly one"),
                  ({"rows": [{"throttle": 1, "thrust_g": -1}]}, "0 or more"),
                  ({"rows": ROWS + [ROWS[0]]}, "same throttle"),
                  ({"rows": ROWS, "colour": 1}, "colour"),
                  ({"rows": [ROWS[0], {"rpm": 1, "thrust_g": 1}]}, "same in every row")):
    check(f"not readable: {word}", word in why(A.read_table, bad, "t"), why(A.read_table, bad, "t"))

section("between rows, never past them")
check("at a row", near(A.read_at(T, 50), 0.05 * G) and A.read_at(T, 100, "current_a") == 8)
check("half way", near(A.read_at(T, 75), 0.1 * G) and near(A.read_at(T, 75, "current_a"), 5))
check("above is nothing", A.read_at(T, 100.01) is None)
holes = A.read_table({"rows": [{"throttle": 10, "thrust_g": 1}, {"throttle": 20, "thrust_g": 2,
                                                              "current_a": 1}]}, "t")
check("below is nothing", A.read_at(holes, 9.9) is None)
check("a current a row lacks is nothing", A.read_at(holes, 15, "current_a") is None
      and A.read_at(holes, 20, "current_a") == 1)

section("hover")
x, notes = A.hover_setting([(T, 1.0)] * 4, 0.157 * G)
check("throttle 39.25", near(x, 39.25, 1e-9) and notes == [], x)
check("with 6.28 A in all", near(4 * A.read_at(T, x, "current_a"), 6.28))
x, _ = A.hover_setting([(T, 0.5)] * 4, 0.157 * G)
check("tilted motors need more", near(x, 50 + (78.5 - 50) / 2, 1e-9), x)
check("too heavy is said with both numbers",
      "no setting" in why(A.hover_setting, [(T, 1.0)], 0.151 * G))
check("below the lowest row is not extrapolated",
      "nothing is extrapolated" in why(A.hover_setting, [(holes, 1.0)], 0.0005 * G))
check("tables against different things share no setting",
      "no one setting" in why(A.hover_setting, [(T, 1.0), (newtons, 1.0)], 0.1))
dip = A.read_table({"rows": [{"throttle": 0, "thrust_n": 0}, {"throttle": 1, "thrust_n": 2},
                             {"throttle": 2, "thrust_n": 0}]}, "t")
x, notes = A.hover_setting([(dip, 1.0)], 1.0)
check("two crossings give the lower and say so", near(x, 0.5) and notes and dip["falls"])

section("momentum theory and drag")
want = 1.0 ** 1.5 / math.sqrt(2 * 1.2 * math.pi * 0.05 ** 2)
check("ideal power", near(A.ideal_hover_power_w(1.0, 100, 1.2), want), want)
check("drag: 1/2 x 1.2 x 100 x 1 x 0.01 m2 = 0.6 N", near(A.drag_force_n(1.2, 10, 1.0, 10000), 0.6))
check("a direction is made a unit", A.unit([0, 3, 4], "d") == (0.0, 0.6, 0.8))
check("no direction is nothing", "cannot be" in why(A.unit, [0, 0, 0], "d"))

raise SystemExit(report(min_checks=27))
