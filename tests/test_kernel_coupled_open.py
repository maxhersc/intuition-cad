"""What the caller decides in `simulate("coupled")` (docs/sim/coupled.md): a link written as code,
the limits it can raise, and doubts that count against the limits they bear on.

    dx/dt = -x/2 as a `state`, and as code with its own memory: the same numbers, and the exact
    exp(-t/2) to first order in the step, at two steps
    4,000 steps and 2,000 characters: refused, and run when the call says more

SKIPS without a kernel."""
import math
import os
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-open-"))


def ask(**args):
    reply = K.request("measure", query="coupled", args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def code(name, text):
    path = TMP / f"{name}.py"
    path.write_text(text, encoding="utf-8")
    return {"file": str(path), "path": str(path)}


def signal(m, name, which="end"):
    return ((m.get("signals") or {}).get(name) or {}).get(which, float("nan"))


EULER = """
def link(t, values, state):
    last = state.get("t", t)
    state["x"] = state["x"] + (t - last) * (-values["k"] * state["x"])
    state["t"] = t
    return {"x": state["x"]}
"""
section("a link that is code, against the same as a formula and the exact answer")
exact, errors = math.exp(-2.5), {}
for step in (0.05, 0.025):
    by_formula = ask(duration_s=5, step_s=step, check=False, states={"x": {"start": 1, "rate": "=-0.5*x"}})
    by_code = ask(duration_s=5, step_s=step, check=False, signals={"seen": "=law.x"}, watch=["seen"],
                  code={"law": {**code("euler", EULER), "values": {"k": "=0.5 + 0*t"}, "state": {"x": 1.0}}})
    a, b = signal(by_formula, "x"), signal(by_code, "seen")
    check(f"the same numbers at a step of {step} s", abs(a - b) < 2e-6, (a, b, by_code.get("summary")))
    errors[step] = abs(b - exact)
    print(f"   step {step}: code {b}, formula {a}, exact {exact:.9g}, off {errors[step]:.3e}")
check("first order in the step: half the step, half the error", 0.4 < errors[0.025] / errors[0.05] < 0.6,
      errors)
m = ask(duration_s=5, step_s=0.05, signals={"seen": "=law.x"}, limits=[{"of": "law.x", "max": 2}],
        code={"law": {**code("euler", EULER), "values": {"k": 0.5}, "state": {"x": 1.0}}})
check("the half-step pass starts from a fresh state, and agrees", m.get("step_check", {}).get("close") is True
      and m.get("ok") is True and m["limits"][0]["doubts"] == [], (m.get("step_check"), m.get("limits")))
m = ask(duration_s=1, step_s=0.1, signals={"seen": "=law.y"}, check=False,
        code={"law": code("raises", "def link(t, values, state):\n    return {'y': 1 / (0.45 > t)}\n")})
check("a link that raises ends the run there, with its line", m.get("status") == "CUT SHORT"
      and "return {'y': 1 / (0.45 > t)}" in m["summary"] + " ".join(m["warnings"])
      and abs(m.get("reached_s", 0) - 0.4) < 1e-9, (m.get("status"), m.get("warnings"), m.get("summary")))

section("limits the caller raises")
slow = dict(duration_s=10, step_s=10 / 6000, check=False, states={"x": {"start": 1, "rate": "=-0.5*x"}})
m = ask(**slow)
check("6,000 steps is refused by default, naming `max_steps` and what it would cost",
      m.get("measured") is False and "max_steps" in m["summary"] and "MB" in m["summary"], m.get("summary"))
m = ask(**slow, max_steps=6000, history=40)
check("...and runs when the call raises it, with its cost said",
      m.get("measured") is True and m.get("steps") == 6000 and m.get("cost", {}).get("default_most") == 4000
      and abs(signal(m, "x") - math.exp(-5)) < 2e-5, (m.get("steps"), m.get("cost"), signal(m, "x")))
check("...with as much history as asked", len((m.get("signals") or {}).get("x", {}).get("history", [])) == 40,
      m.get("summary"))
long = "=" + " + ".join(["t"] * 600)
short = dict(duration_s=1, step_s=0.5, check=False, signals={"s": long},
             states={"x": {"start": 0, "rate": 0}})
m = ask(**short)
check("a formula past 2,000 characters is refused, naming the argument",
      m.get("measured") is False and "max_formula_chars" in m["summary"], m.get("summary"))
m = ask(**short, max_formula_chars=5000)
check("...and is read when raised", abs(signal(m, "s") - 600) < 1e-9, (signal(m, "s"), m.get("summary")))

section("a doubt counts against the limits it bears on")
#: `fast` swings far too fast for a step of 1 s; `slow` does not change at all
ROUGH = dict(duration_s=10, step_s=1,
             states={"fast": {"start": 1, "rate": "=-1.6*fast"}, "slow": {"start": 1, "rate": 0}},
             signals={"reads_fast": "=fast * 2"})
m = ask(**ROUGH, limits=[{"of": "slow", "max": 2}, {"of": "reads_fast", "max": 5},
                         {"of": "slow + 0*last(reads_fast, 0)", "max": 2}])
rows = m.get("limits") or [{}, {}, {}]
check("the step is too coarse for one signal, and the answer says so",
      any("TOO COARSE" in w for w in m.get("doubts", [])), m.get("doubts"))
check("a limit on an unrelated signal carries no doubt", rows[0].get("doubts") == [], rows[0])
check("one on a signal that rests on it does", any("TOO COARSE" in d for d in rows[1].get("doubts", [])),
      rows[1])
check("...and one that reads it a step late does too", bool(rows[2].get("doubts")), rows[2])
m = ask(**ROUGH, limits=[{"of": "reads_fast", "max": 5}], step_tolerance=50)
check("a raised tolerance is stated, and what it let pass is listed",
      m.get("tolerances") == {"step_tolerance": 50.0} and m.get("set_aside")
      and "step_tolerance 50" in m.get("summary", "") and m["limits"][0]["doubts"] == [],
      (m.get("tolerances"), m.get("set_aside"), m.get("summary")))

raise SystemExit(report(min_checks=15))
