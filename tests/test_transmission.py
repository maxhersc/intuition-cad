"""Torque through motion links (SIMULATION_DYNAMICS.md 4.2): the arithmetic, no kernel.

Known answers, by hand: a 3:1 reduction holding 0.9 N*m on its output asks 0.3 N*m
of its driver, and 0.3 / 0.8 = 0.375 N*m at 80 % efficiency; two 3:1 stages at 0.9
each ask 0.9 / 9 / 0.81 N*m; a leadscrew of 8 mm lead holding 100 N asks
100 x 0.008 / (2 pi) / eta N*m.

What the tests exist to keep true:

* A STATED EFFICIENCY IS KEPT UNDER `efficiency`, with its source; one with no
  source is kept as a guess; one that cannot be an efficiency is not used, in words.
* NONE STATED IS 1, and the caller can see it was none.
* TERMS THAT CANCEL IN A LOSSY TRAIN ARE SAID TO.
"""
import importlib
import math
import sys
import types

from _harness import ROOT, check, report, section

# The kernel package imports FreeCAD; this module and `structural` do not, so they
# are loaded under a package of their own that runs no `__init__`.
_pure = types.ModuleType("athena_pure")
_pure.__path__ = [str(ROOT / "kernel" / "athena_kernel")]
sys.modules["athena_pure"] = _pure
T = importlib.import_module("athena_pure.transmission")


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) <= tol


def one(name, driver, driven, k, eta=None):
    return {"name": name, "driver": driver, "driven": driven, "k": k, "efficiency": eta}


section("what a link keeps")
fields, words = T.stated_efficiency(0.8, "datasheet: gearbox page")
check("kept with its source", fields == {"efficiency": 0.8, "efficiency_source": "datasheet: gearbox page"})
check("and nothing to say", words == "")
fields, words = T.stated_efficiency(0.8, None)
check("no source is a guess", fields == {"efficiency": 0.8, "efficiency_source": "guess"} and "guess" in words)
fields, words = T.stated_efficiency(0.8, "the internet")
check("an untagged source is a guess that keeps the text", fields["efficiency_source"] == "guess: the internet")
for bad in (0, 85, -1, "high"):
    fields, words = T.stated_efficiency(bad, "measured: x")
    check(f"{bad!r} is not used", "efficiency" not in fields and "NOT USED" in words, words)
check("nothing stated keeps nothing", T.stated_efficiency(None, None) == ({}, ""))
check("a source alone is said", "no efficiency" in T.stated_efficiency(None, "guess")[1])

section("units")
check("revolute to revolute is the ratio", near(T.si_ratio("revolute", "revolute", -1 / 3), -1 / 3))
check("a leadscrew is lead / 2 pi metres a radian",
      near(T.si_ratio("revolute", "slider", 8 / 360), 0.008 / (2 * math.pi)))
check("a rack driving a pinion is its inverse",
      near(T.si_ratio("slider", "revolute", 360 / 8), 2 * math.pi / 0.008, 1e-6))
check("slider to slider is the ratio", near(T.si_ratio("slider", "slider", 2), 2))

section("one reduction")
own = {"motor": 0.0, "arm": 0.9}
got = T.reflect(own, [one("g", "motor", "arm", 1 / 3)])
check("lossless: a third", near(got["motor"]["load"], 0.3))
check("the driven joint keeps its own load", near(got["arm"]["load"], 0.9))
got = T.reflect(own, [one("g", "motor", "arm", 1 / 3, 0.8)])
check("at 0.8: 0.375", near(got["motor"]["load"], 0.375))
got = T.reflect(own, [one("g", "motor", "arm", -1 / 3, 0.8)])
check("an outside gear pair turns the sign", near(got["motor"]["load"], -0.375))
check("nothing opposed with nothing else to cancel", T.opposed(got["motor"]) is None)

section("two stages and a screw")
got = T.reflect({"a": 0.0, "b": 0.0, "c": 0.9},
                [one("1", "a", "b", 1 / 3, 0.9), one("2", "b", "c", 1 / 3, 0.9)])
check("two stages: 0.9 / 9 / 0.81", near(got["a"]["load"], 0.9 / 9 / 0.81))
check("the middle shaft is judged too", near(got["b"]["load"], 0.9 / 3 / 0.9))
check("everything below is listed", got["a"]["downstream"] == {"b", "c"})
k = T.si_ratio("revolute", "slider", 8 / 360)
got = T.reflect({"screw": 0.0, "nut": -100.0}, [one("s", "screw", "nut", k, 0.4)])
check("a screw: F lead / 2 pi / eta", near(got["screw"]["load"], -100 * 0.008 / (2 * math.pi) / 0.4))

section("what cannot be told apart is said")
got = T.reflect({"m1": 0.0, "m2": 0.0, "out": 1.0},
                [one("a", "m1", "out", 0.5), one("b", "m2", "out", 0.5)])
check("two drivers each get all of it",
      near(got["m1"]["load"], 0.5) and "unknown" in got["m1"]["notes"][0])
got = T.reflect({"a": 1.0, "b": 1.0}, [one("f", "a", "b", 1.0), one("r", "b", "a", 1.0)])
check("a loop of links ends and says so", any("loop" in n for n in got["a"]["notes"]))
got = T.reflect({"a": 0.0, "b": 1.0}, [one("x", "a", "b", 0.5), one("y", "a", "b", 0.5)])
check("two links on one pair count once",
      near(got["a"]["load"], 0.5) and any("'y'" in n for n in got["a"]["notes"]))
got = T.reflect({"a": 0.5, "b": -1.0}, [one("g", "a", "b", 0.5, 0.5)])
check("a lossy train that cancels says the larger side",
      near(got["a"]["load"], -0.5) and near(T.opposed(got["a"]), 1.0), got["a"]["load"])
got = T.reflect({"a": 0.5, "b": -1.0}, [one("g", "a", "b", 0.5, 1.0)])
check("a lossless one that cancels just cancels", T.opposed(got["a"]) is None)

raise SystemExit(report(min_checks=24))
