"""The machine-test acceptance kinds (SIMULATION_MACHINES.md, tool 5), with no
kernel: a fake `measure` returns the shape of answer the kernel's queries give
(`mechanics.py`), and what is checked is what the HARNESS decides from it.

The decisions that matter:

* PASS needs a COMPLETE answer. A mass nobody gave, a sweep cut short: NOT
  MEASURED, never passed. A `guess` (the caller's own estimate) is judged on its
  number and named in the verdict (SOURCES_INFORM.md); `AGENT_FIGURES_PASS =
  False` puts back NOT MEASURED for it.
* A figure that is only a BOUND can still FAIL an item it already breaks: a
  total mass that is a lower bound and is over its maximum, a reach cut short
  and already past its limit. It cannot pass one, except a lower bound that
  already clears a minimum.
* An INCOMPLETE torque or balance proves nothing in either direction (an
  unweighed body can act either way).
* An item carries the SAME arguments as the query, so what the agent tested is
  what `done` re-measures; a stray field is refused rather than dropped.
* A re-declared item with other numbers is REVISED.

Every check was broken on purpose; the list is in the commit.
"""
from _harness import check, report, section

import acceptance as A


def item(**kw):
    got, problems = A.normalise_item(kw)
    assert got is not None, problems
    return got


def refused(**kw):
    got, problems = A.normalise_item(kw)
    return "; ".join(problems) if got is None else ""


class Kernel:
    """A `measure` that records the call and answers from a table."""

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def __call__(self, query, **args):
        self.calls.append((query, args))
        got = self.answers[query]
        if isinstance(got, Exception):
            raise got
        return got


def result(it, kernel, state=None):
    state = state or {"bodies": [{"name": "Bar", "volume_cm3": 10.0}]}
    return A.evaluate([it], state, measure=kernel)[0]


# ═════════════════════════════════════════════════════════════════════════════
section("Declaring: the same fields as the query, and nothing else")

check("the six kinds, `held`, the two finite-element, the two temperature, the three print, four make, three cnc "
      "and three lifting kinds are listed with their fields for the agent",
      all(k in A.KINDS and k in A.DEEP and k in A.kinds_text() for k in A.MACHINE) and len(A.MACHINE) == 26
      and set(A.LIFTING_ARGS) <= set(A.MACHINE) and "held" in A.MACHINE
      and {"fem_stress", "fem_displacement", "thermal_max", "flow_max", "flow_force"} <= set(A.MACHINE)
      and set(A.PRINT_KINDS) <= set(A.MACHINE) and set(A.MAKE_KINDS) <= set(A.MACHINE)
      and set(A.CNC_KINDS) <= set(A.MACHINE))
m = item(id="swing", says="the arm swings 0-90 with no collision", kind="motion",
         joints=[{"joint": "Swing", "from": 0, "to": 90}], steps=30,
         ignore=[["A", "B", "a shaft in its bearing"]])
check("a motion item keeps the sweep's arguments and no limits",
      m["sim"]["steps"] == 30 and m["sim"]["joints"][0]["joint"] == "Swing"
      and m["limits"] == {} and "motion" == m["kind"], m)
check("a stray field is refused, naming it and the fields that exist",
      "no field 'colour'" in refused(id="a", says="s", kind="motion", colour=1)
      and "joints" in refused(id="a", says="s", kind="motion", colour=1))
check("a field of another kind is refused: `max_g` is not a motion's",
      "no field 'max_g'" in refused(id="a", says="s", kind="motion", max_g=5))
check("a joints field must be a list", "must be a list" in refused(
      id="a", says="s", kind="motion", joints="Swing"))
check("a pose must be an object", "must be an object" in refused(
      id="a", says="s", kind="mass", pose=[1], max_g=5))
check("a mass needs a bound", "a number" in refused(id="a", says="s", kind="mass"))
check("a reach needs its body and a bound",
      "`body`" in refused(id="a", says="s", kind="reach", max_mm=300)
      and "a number" in refused(id="a", says="s", kind="reach", body="Bar"))
check("a joint torque needs the joint and a limit; with no limit_source the limit is kept as a guess",
      "`joint`" in refused(id="a", says="s", kind="joint_torque", max_load=0.3,
                           limit_source="brief: x")
      and "max_load" in refused(id="a", says="s", kind="joint_torque", joint="J",
                                limit_source="brief: x")
      and refused(id="a", says="s", kind="joint_torque", joint="J", max_load=0.3) == ""
      and item(id="a", says="s", kind="joint_torque", joint="J",
               max_load=0.3)["limit_source"] == A.NO_LIMIT_SOURCE)
check("a limit source that is not tagged is kept as a guess, quoting what was said",
      item(id="a", says="s", kind="joint_torque", joint="J", max_load=0.3,
           limit_source="I think 0.3")["limit_source"].startswith("guess: 'I think 0.3'"))
check("a structure beam needs a limit and the numbers it is computed from",
      "give a limit" in refused(id="a", says="s", kind="structure", case="cantilever_tip",
                                section={"rect": [10, 10]}, E_gpa=200, source="datasheet: x",
                                length_mm=100, load_n=5)
      and "needs `E_gpa`" in refused(id="a", says="s", kind="structure", case="cantilever_tip",
                                     section={"rect": [10, 10]}, source="datasheet: x",
                                     length_mm=100, load_n=5, max_deflection_mm=1))
check("a column needs its load, and only a buckling factor applies to it",
      "`load_n`" in refused(id="a", says="s", kind="structure", section={"rect": [10, 10]},
                            E_gpa=200, source="datasheet: x", length_mm=100,
                            min_buckling_factor=2)
      and "does not apply to a column" in refused(
          id="a", says="s", kind="structure", section={"rect": [10, 10]}, E_gpa=200,
          source="datasheet: x", length_mm=100, load_n=5, max_deflection_mm=1))
check("a section read from a body needs no length", not refused(
      id="a", says="s", kind="structure", case="cantilever_tip",
      section={"body": "Bar", "axis": "x"}, E_gpa=200, source="datasheet: x",
      load_n=5, max_deflection_mm=1))
check("the item reads in words for the agent's list",
      "no new collision sweeping Swing" in A.describe(m)
      and "swinging" not in A.describe(m))

old = item(id="t", says="s", kind="joint_torque", joint="Shoulder", max_load=0.3,
           limit_source="brief: the person")
new = item(id="t", says="s", kind="joint_torque", joint="Shoulder", max_load=0.9,
           limit_source="brief: the person")
merged, problems, notes = A.merge([old], [{"id": "t", "says": "s", "kind": "joint_torque",
                                           "joint": "Shoulder", "max_load": 0.9,
                                           "limit_source": "brief: the person"}])
check("raising the limit on an item is REVISED and says what it was",
      merged and merged[0]["revised"] == 1 and "0.3" in merged[0]["was"] and notes, (merged, problems))
check("a changed pose is a revision too",
      A._signature(item(id="m", says="s", kind="mass", max_g=5, pose={"E": 0}))
      != A._signature(item(id="m", says="s", kind="mass", max_g=5, pose={"E": 30})))

# ═════════════════════════════════════════════════════════════════════════════
section("Before a kernel is asked: NOT CHECKED")

r = A.evaluate([m], {"bodies": []}, measure=None)[0]
check("the cheap pass leaves a machine item unchecked", r.status == A.UNCHECKED, r.as_dict())
r = A.evaluate([m], {"bodies": []}, measure=lambda *a, **k: (_ for _ in ()).throw(
    A.Unavailable("there is no kernel here")))[0]
check("a backend that cannot answer is NOT MEASURED, not failed",
      r.status == A.UNMEASURED and "no kernel" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("motion: no new collision")

k = Kernel(sweep={"ok": True, "complete": True, "summary": "no collision over 31 poses (Swing step 3), 1 part pair(s) tested"})
r = result(m, k)
check("a clean complete sweep passes, and the item's own arguments went to the kernel",
      r.status == A.PASS and k.calls[0][0] == "sweep" and k.calls[0][1]["steps"] == 30
      and k.calls[0][1]["ignore"] == [["A", "B", "a shaft in its bearing"]], (r.as_dict(), k.calls))
check("the measured text is the kernel's own sentence", "no collision over 31 poses" in r.measured)
# exp7/gearbox/program-held/r4: the kernel's sweep said "already overlapping
# before the sweep: Housing and Output (143.846 mm3)" on its LAST line, the item
# kept only the first, and the agent was shown a clean PASS over a shaft sunk
# into its boss. The verdict stays the kernel's (no NEW collision); the text
# carries every line the kernel wrote.
r = result(m, Kernel(sweep={"ok": True, "complete": True, "summary":
                            "no collision over 49 poses (in step 3.75), 6 part pair(s) tested\n"
                            "COARSE: in needed more than 1500 steps\n"
                            "already overlapping before the sweep: Housing and Output (143.846 mm3)"}))
check("a motion item's text carries the overlap that was there before the sweep",
      "already overlapping before the sweep: Housing and Output (143.846 mm3)" in r.measured,
      r.as_dict())
check("... and every other line the kernel wrote (COARSE), on the item's one line",
      "COARSE" in r.measured and "\n" not in r.measured, r.as_dict())
check("... and the verdict is still the kernel's: no NEW collision is a pass",
      r.status == A.PASS, r.as_dict())
r = result(m, Kernel(sweep={"ok": False, "complete": True,
                            "summary": "COLLISION: BarPart meets FramePart from about Swing = 12.01"}))
check("a collision FAILS and the text names the parts and the angle",
      r.status == A.FAIL and "BarPart" in r.measured and "12.01" in r.measured, r.as_dict())
r = result(m, Kernel(sweep={"ok": None, "complete": False, "summary": "no collision over 5 poses in the poses reached"}))
check("a sweep cut short is NOT MEASURED, never a pass, and says it did not finish",
      r.status == A.UNMEASURED and "did not finish" in r.measured, r.as_dict())
r = result(m, Kernel(sweep=ValueError("kernel said no")))
check("a kernel failure is the item's FAIL with the reason",
      r.status == A.FAIL and "kernel said no" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("reach: the farthest point, and a bound that already breaks the limit")

rc = item(id="reach", says="the tip reaches 150-300 mm", kind="reach", body="Link2",
          from_point=[0, 0, 25], joints=["Shoulder"], min_mm=150, max_mm=300)
k = Kernel(sweep={"complete": True, "reach": {"max_mm": 180.139}})
r = result(rc, k, {"bodies": [{"name": "Link2", "volume_cm3": 1.0}]})
check("a reach inside its bounds passes; the sweep is asked for reach only",
      r.status == A.PASS and "180.14 mm" in r.measured
      and k.calls[0][1]["collisions"] is False
      and k.calls[0][1]["reach"] == {"body": "Link2", "from_point": [0, 0, 25]}, (r.as_dict(), k.calls))
r = result(rc, Kernel(sweep={"complete": True, "reach": {"max_mm": 310}}),
           {"bodies": [{"name": "Link2", "volume_cm3": 1.0}]})
check("a reach past its maximum fails", r.status == A.FAIL, r.as_dict())
r = result(rc, Kernel(sweep={"complete": True, "reach": {"max_mm": 100}}),
           {"bodies": [{"name": "Link2", "volume_cm3": 1.0}]})
check("a reach under its minimum fails", r.status == A.FAIL, r.as_dict())
r = result(rc, Kernel(sweep={"complete": False, "reach": {"max_mm": 100}}),
           {"bodies": [{"name": "Link2", "volume_cm3": 1.0}]})
check("a CUT-SHORT sweep under the maximum proves nothing: NOT MEASURED", r.status == A.UNMEASURED, r.as_dict())
r = result(rc, Kernel(sweep={"complete": False, "reach": {"max_mm": 320}}),
           {"bodies": [{"name": "Link2", "volume_cm3": 1.0}]})
check("a CUT-SHORT sweep already past the maximum FAILS (more poses only reach further)",
      r.status == A.FAIL, r.as_dict())
r = result(rc, Kernel(sweep={"complete": True, "reach": {"max_mm": 200}}), {"bodies": []})
check("a reach on a body that is not there fails with the bodies listed or 'nothing built'",
      r.status == A.FAIL, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("mass: a lower bound can fail a maximum, and clear a minimum, never pass a range")

mm = item(id="mass", says="under 500 g", kind="mass", max_g=500)
whole = {"total_mass_g": 392.5, "complete": True, "missing": [], "guessed": [],
         "bodies": [{"name": "Base", "mass_g": 251.2}]}
k = Kernel(mass=whole)
r = result(mm, k)
check("a complete total under the maximum passes, with the number",
      r.status == A.PASS and "392.50 g" in r.measured, r.as_dict())
r = result(item(id="m", says="s", kind="mass", max_g=300), k)
check("a complete total over the maximum fails", r.status == A.FAIL, r.as_dict())
part = {"total_mass_g": 600.0, "complete": False, "missing": ["Servo"], "guessed": [], "bodies": []}
r = result(mm, Kernel(mass=part))
check("an INCOMPLETE total already over the maximum FAILS: more mass only adds",
      r.status == A.FAIL and "lower bound" in r.measured and "Servo" in r.measured, r.as_dict())
r = result(mm, Kernel(mass={**part, "total_mass_g": 300.0}))
check("an INCOMPLETE total under the maximum is NOT MEASURED (the servo may tip it over)",
      r.status == A.UNMEASURED, r.as_dict())
r = result(item(id="m", says="s", kind="mass", min_g=250), Kernel(mass={**part, "total_mass_g": 300.0}))
check("an INCOMPLETE total that already clears a MINIMUM passes",
      r.status == A.PASS, r.as_dict())
r = result(item(id="m", says="s", kind="mass", min_g=250, max_g=500),
           Kernel(mass={**part, "total_mass_g": 300.0}))
check("but never a range: the unweighed body might push it past the maximum",
      r.status == A.UNMEASURED, r.as_dict())
r = result(mm, Kernel(mass={**whole, "guessed": ["Servo"]}))
check("a GUESSED mass in the total is judged on the number (PASS), the estimate named",
      r.status == A.PASS and "own estimate of the mass of Servo" in r.measured and "392.50" in r.measured,
      r.as_dict())
A.AGENT_FIGURES_PASS = False
r = result(mm, Kernel(mass={**whole, "guessed": ["Servo"]}))
check("  ...with AGENT_FIGURES_PASS off it reads NOT MEASURED, as before 2026-12-08",
      r.status == A.UNMEASURED and "392.50" in r.measured, r.as_dict())
A.AGENT_FIGURES_PASS = True
mb = item(id="m", says="the servo 9-10 g", kind="mass", body="Servo", min_g=9, max_g=10)
r = result(mb, Kernel(mass={**whole, "bodies": [{"name": "Servo", "mass_g": 9.0}]}),
           {"bodies": [{"name": "Servo", "volume_cm3": 1}]})
check("a body's own mass is checked against its own bounds", r.status == A.PASS and "9.00 g" in r.measured, r.as_dict())
r = result(mb, Kernel(mass={**whole, "bodies": [{"name": "Servo", "mass_g": None}], "missing": ["Servo"]}),
           {"bodies": [{"name": "Servo", "volume_cm3": 1}]})
check("a body with no material and no stated mass is NOT MEASURED", r.status == A.UNMEASURED, r.as_dict())
r = result(mb, Kernel(mass=whole), {"bodies": [{"name": "Other", "volume_cm3": 1}]})
check("a body that does not exist fails and the bodies are listed",
      r.status == A.FAIL and "no body named 'Servo'" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("balance: inside the support by a margin, INCOMPLETE proves nothing")

bal = item(id="stand", says="it stands", kind="balance", pose={"Shoulder": -45})
inside = {"margin_mm": 12.4, "complete": True, "guessed": [], "summary": "centre of mass is 12.40 mm inside"}
r = result(bal, Kernel(balance=inside))
check("inside by 12.4 mm passes (the default margin is 0)", r.status == A.PASS and "12.40 mm inside" in r.measured, r.as_dict())
r = result(bal, Kernel(balance={**inside, "margin_mm": -3.0}))
check("outside fails and says OUTSIDE", r.status == A.FAIL and "3.00 mm OUTSIDE" in r.measured, r.as_dict())
r = result(item(id="s", says="s", kind="balance", min_margin_mm=15), Kernel(balance=inside))
check("a required margin of 15 mm fails at 12.4", r.status == A.FAIL, r.as_dict())
r = result(bal, Kernel(balance={**inside, "complete": False, "summary": "INCOMPLETE: no mass for Servo"}))
check("INCOMPLETE masses prove neither: NOT MEASURED even when the number is inside",
      r.status == A.UNMEASURED, r.as_dict())
r = result(bal, Kernel(balance={**inside, "margin_mm": -50.0, "complete": False}))
check("  ...and not even a failure when the number is outside", r.status == A.UNMEASURED, r.as_dict())
r = result(bal, Kernel(balance={**inside, "guessed": ["Battery"]}))
check("a guessed mass is judged on the number (PASS), the estimate named",
      r.status == A.PASS and "own estimate of the mass of Battery" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("joint_torque: the load against a limit with a source")

jt = item(id="shoulder", says="shoulder under 0.35 N.m at full reach", kind="joint_torque",
          joint="Shoulder", payload={"mass_g": 100, "source": "brief: 100 g", "body": "Link2",
                                     "at": [180, 0, 25]},
          max_load=0.35, limit_source="brief: the person's 0.35 N.m")
row = {"joint": "Shoulder", "load_abs": 0.301233, "unit": "N*m", "complete": True,
       "missing": [], "guessed": []}
k = Kernel(statics={"joints": [row], "skipped": []})
r = result(jt, k)
check("a complete sourced load under the limit passes, and the text carries the limit and its source",
      r.status == A.PASS and "0.3012 N*m against a limit of 0.35 N*m" in r.measured
      and "brief: the person's 0.35 N.m" in r.measured, r.as_dict())
check("the kernel was asked for that joint only, with the item's payload",
      k.calls[0][0] == "statics" and k.calls[0][1]["joints"] == ["Shoulder"]
      and k.calls[0][1]["payload"]["mass_g"] == 100 and "joint" not in k.calls[0][1], k.calls)
r = result(item(id="s", says="s", kind="joint_torque", joint="Shoulder", max_load=0.25,
                limit_source="datasheet: servo page"), k)
check("a load over the limit fails", r.status == A.FAIL, r.as_dict())
r = result(jt, Kernel(statics={"joints": [{**row, "complete": False, "missing": ["Servo"]}], "skipped": []}))
check("an INCOMPLETE load (an unweighed servo outboard) is NOT MEASURED against any limit",
      r.status == A.UNMEASURED and "INCOMPLETE" in r.measured and "Servo" in r.measured, r.as_dict())
r = result(jt, Kernel(statics={"joints": [{**row, "load_abs": 5.0, "complete": False,
                                           "missing": ["Servo"]}], "skipped": []}))
check("  ...even when the known masses alone are over the limit (the unweighed one might oppose them)",
      r.status == A.UNMEASURED, r.as_dict())
r = result(jt, Kernel(statics={"joints": [{**row, "guessed": ["payload"]}], "skipped": []}))
check("a guessed mass in the load is judged on the number (PASS), the estimate named",
      r.status == A.PASS and "own estimate of payload" in r.measured, r.as_dict())
guess_limit = item(id="s", says="s", kind="joint_torque", joint="Shoulder", max_load=0.35,
                   limit_source="guess: servo torque from memory")
r = result(guess_limit, k)
check("a GUESSED limit is judged (PASS under it), the number shown and the limit named an estimate",
      r.status == A.PASS and "0.3012" in r.measured and "own estimate of the limit" in r.measured,
      r.as_dict())
A.AGENT_FIGURES_PASS = False
check("  ...with AGENT_FIGURES_PASS off it reads NOT MEASURED, as before",
      result(guess_limit, k).status == A.UNMEASURED)
A.AGENT_FIGURES_PASS = True
r = result(jt, Kernel(statics={"joints": [], "skipped": ["Shoulder (rigid): a fixed joint holds everything"]}))
check("a joint that cannot be loaded is NOT MEASURED with the reason",
      r.status == A.UNMEASURED and "rigid" in r.measured, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("structure: closed form against a limit")

beam = {"deflection_mm": 0.2, "max_bending_stress_mpa": 60.0, "safety_factor": 4.1667,
        "reliable": True, "guessed": False, "source": "datasheet: textbook steel",
        "summary": "cantilever ..."}
st = item(id="arm", says="the beam deflects under 0.5 mm and holds 2x", kind="structure",
          case="cantilever_tip", section={"rect": [10, 10]}, length_mm=100, E_gpa=200,
          yield_mpa=250, source="datasheet: textbook steel", load_n=100,
          max_deflection_mm=0.5, min_safety_factor=2)
k = Kernel(beam=beam)
r = result(st, k)
check("deflection and safety factor within their limits pass, with the source in the text",
      r.status == A.PASS and "datasheet: textbook steel" in r.measured, r.as_dict())
check("the kernel got the beam's own arguments", k.calls[0][0] == "beam"
      and k.calls[0][1]["E_gpa"] == 200 and k.calls[0][1]["case"] == "cantilever_tip"
      and "max_deflection_mm" not in k.calls[0][1], k.calls)
r = result(item(id="arm", says="s", kind="structure", case="cantilever_tip", section={"rect": [10, 10]},
                length_mm=100, E_gpa=200, yield_mpa=250, source="datasheet: textbook steel",
                load_n=100, max_deflection_mm=0.1), k)
check("a deflection over its limit fails", r.status == A.FAIL, r.as_dict())
r = result(item(id="x", says="s", kind="structure", case="cantilever_tip", section={"rect": [10, 10]},
                length_mm=100, E_gpa=200, yield_mpa=250, source="datasheet: x", load_n=100,
                min_safety_factor=5), k)
check("a safety factor under its minimum fails", r.status == A.FAIL, r.as_dict())
r = result(st, Kernel(beam={**beam, "guessed": True}))
check("a GUESSED modulus is judged on the numbers (PASS), the material values named as estimates",
      r.status == A.PASS and "own estimate of the material values" in r.measured, r.as_dict())
r = result(st, Kernel(beam={**beam, "reliable": False}))
check("a deflection past the linear theory's range is NOT MEASURED", r.status == A.UNMEASURED, r.as_dict())
r = result(item(id="x", says="s", kind="structure", case="cantilever_tip", section={"rect": [10, 10]},
                length_mm=100, E_gpa=200, source="datasheet: x", load_n=100, min_safety_factor=2),
           Kernel(beam={**beam, "safety_factor": None}))
check("a safety factor with no yield given is NOT MEASURED", r.status == A.UNMEASURED, r.as_dict())

col = item(id="col", says="the column holds 2x its load", kind="structure",
           section={"rect": [10, 10]}, length_mm=500, E_gpa=200, yield_mpa=250,
           source="datasheet: textbook steel", load_n=3000, min_buckling_factor=2)
r = result(col, Kernel(buckle={"factor": 2.19, "critical_load_n": 6579.7, "guessed": False,
                               "source": "datasheet: textbook steel", "summary": "..."}))
check("a buckling factor of 2.19 against 2 passes", r.status == A.PASS and "2.19" in r.measured, r.as_dict())
r = result(col, Kernel(buckle={"factor": 1.4, "critical_load_n": 4200.0, "guessed": False,
                               "source": "datasheet: x", "summary": "..."}))
check("1.4 against 2 fails", r.status == A.FAIL, r.as_dict())
r = result(col, Kernel(buckle={"factor": None, "critical_load_n": None, "yield_load_n": 25000,
                               "guessed": False, "source": "datasheet: x", "summary": "BELOW the limit"}))
check("a stocky column where Euler does not hold is NOT MEASURED when the yield bound is above the need",
      r.status == A.UNMEASURED, r.as_dict())
r = result(col, Kernel(buckle={"factor": None, "critical_load_n": None, "yield_load_n": 5000,
                               "guessed": False, "source": "datasheet: x", "summary": "BELOW the limit"}))
check("  ...and FAILS when even the yield load is under factor x load (5000 < 6000)",
      r.status == A.FAIL, r.as_dict())

# ═════════════════════════════════════════════════════════════════════════════
section("The gate: a failing machine item refuses done, an unmeasured one does not")

res = A.evaluate([m, jt], {"bodies": [{"name": "Bar", "volume_cm3": 10.0}]},
                 measure=Kernel(sweep={"ok": False, "complete": True, "summary": "COLLISION: A meets B"},
                                statics={"joints": [{**row, "complete": False, "missing": ["Servo"]}],
                                         "skipped": []}))
text = A.refusal(res, [])
check("done is refused naming the collision, and says nothing of the unmeasured torque",
      "FAIL swing" in text and "COLLISION" in text and "shoulder" not in text.split("FAIL swing")[1], text)
check("the unmeasured one is reported NOT MEASURED in the digest and does not block",
      {r.id: r.status for r in res} == {"swing": A.FAIL, "shoulder": A.UNMEASURED})
check("giving up the failing item lets done through and ends the run not done",
      A.refusal(res, [{"id": "swing", "why": "the bar must touch the post here"}]) == ""
      and "not done" in A.ended_word(A.settle(res, [{"id": "swing", "why": "the bar must touch the post here"}]),
                                      finished=True, built=True))

# ═════════════════════════════════════════════════════════════════════════════
section("held: the harness's own item, one FAIL per loose piece")
# Every exp3 arm passed its sheet with servos that lift out (2026-11-28).

LOOSE = {"ok": False, "summary": "NOT HELD", "loose": [
    {"id": "Servo_base", "what": "body", "text": "Servo_base in part Base can slide out +z"},
    {"id": "elbow", "what": "joint", "text": "joint elbow can come apart: Forearm slides off +y"}]}
calls = []


def held_measure(answer):
    def m(query, **args):
        calls.append((query, args))
        if query != "held":
            raise AssertionError(query)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return m


r = A.evaluate([], {"bodies": []}, measure=held_measure(LOOSE), held=True)
check("with no item of kind held the harness adds one, asked with no arguments",
      calls[-1] == ("held", {}) and [x.id for x in r] == ["held:servo_base", "held:elbow"], r)
check("  ...each loose piece is its own FAIL with the kernel's sentence",
      all(x.status == A.FAIL and x.kind == "held" for x in r)
      and r[0].measured == "Servo_base in part Base can slide out +z"
      and r[1].says == "joint elbow holds together", [x.as_dict() for x in r])
why = A.refusal(r, [])
check("  ...done is refused naming both, and says what counts as holding, not how to hold",
      "FAIL held:servo_base" in why and "FAIL held:elbow" in why
      and "library fastener" in why and "bonded" in why and "pocket" not in why, why)
gave = [{"id": "held:elbow", "why": "the elbow is a press fit the kernel cannot see"}]
check("giving up one piece by its id leaves the other refusing",
      "held:servo_base" in A.refusal(r, gave) and "held:elbow" not in A.refusal(r, gave))
gave = [{"id": "held", "why": "everything here is glued, which is not modelled"}]
check("giving up `held` covers every piece, and each is reported given up",
      A.refusal(r, gave) == ""
      and [x.status for x in A.settle(r, gave)] == [A.GIVEN_UP, A.GIVEN_UP])
check("  ...and the run ends not done for two items",
      A.ended_word(A.settle(r, gave), finished=True, built=True)
      == "not done (2 acceptance items not met)")
ok = A.evaluate([], {"bodies": []}, measure=held_measure({"ok": True, "summary": "held: 2 bodies"}),
                held=True)
check("a design that holds is one PASS with the summary",
      [(x.id, x.status, x.measured) for x in ok] == [("held", A.PASS, "held: 2 bodies")])
idle = A.evaluate([], {"bodies": []}, measure=held_measure(
    {"ok": True, "summary": "fewer than two bodies filed in parts: nothing claims to be "
     "held together", "untested": ["Bracket", "Wall"]}), held=True)
check("bodies that could have been tested but are in no part are NOT MEASURED, never a pass "
      "(live run 2026-12-09: a bracket and its wall in no part read PASS held)",
      [(x.id, x.status) for x in idle] == [("held", A.UNMEASURED)]
      and "Bracket, Wall are in no part" in idle[0].measured
      and "make_part" in idle[0].measured, [x.as_dict() for x in idle])
lone = A.evaluate([], {"bodies": []}, measure=held_measure(
    {"ok": True, "summary": "fewer than two bodies filed in parts: nothing claims to be "
     "held together", "untested": []}), held=True)
check("  ...while one body alone (nothing that could come loose) still passes",
      [(x.id, x.status) for x in lone] == [("held", A.PASS)])
check("without `held=True` (the cheap pass, or the gate off) nothing is asked",
      A.evaluate([], {"bodies": []}, measure=held_measure(LOOSE)) == [])
cheap = A.evaluate([], {"bodies": []}, measure=None, held=True)
check("with no measurement (after each operation) it reads NOT CHECKED",
      [(x.id, x.status) for x in cheap] == [("held", A.UNCHECKED)])
broke = A.evaluate([], {"bodies": []}, measure=held_measure(RuntimeError("kernel died")),
                   held=True)
check("a held check that could not run is NOT MEASURED, never a fail",
      [(x.id, x.status) for x in broke] == [("held", A.UNMEASURED)]
      and "kernel died" in broke[0].measured)
own = item(id="held", says="held, the lid glued", kind="held",
           bonded=[["Lid", "Box", "glued along the rim"]])
calls.clear()
A.evaluate([own], {"bodies": []}, measure=held_measure({"ok": True, "summary": "x"}), held=True)
check("an item of kind held the agent declared replaces the harness's, with its bonds",
      calls == [("held", {"bonded": [["Lid", "Box", "glued along the rim"]]})], calls)
_, problems = A.normalise_item({"id": "held", "says": "x", "kind": "size", "axis": "x", "mm": 3})
check("`held` is the harness's id for the held kind only",
      any("harness's own item" in p for p in problems), problems)
_, problems = A.normalise_item({"id": "a:b", "says": "x", "kind": "stated"})
check("an id may not hold `:`, which marks one piece of held", any("`:`" in p for p in problems))
_, problems = A.normalise_item({"id": "h", "says": "x", "kind": "held", "bonded": "glue"})
check("bonded is a list", any("`bonded` must be a list" in p for p in problems), problems)

section("held: sealed in, so it cannot be put together (exp4, 2026-11-28)")
SEALED = {"ok": False, "summary": "held ... BUT SEALED IN", "apart": {"ok": False},
          "loose": [{"id": "apart", "what": "apart",
                     "text": "with the fasteners out, Housing, Servo cannot be taken apart"}]}
r = A.evaluate([], {"bodies": []}, measure=held_measure(SEALED), held=True)
check("a design sealed in fails as its own piece, held:apart, with the kernel's sentence",
      [(x.id, x.status) for x in r] == [("held:apart", A.FAIL)]
      and "put together" in r[0].says and "Housing, Servo" in r[0].measured,
      [x.as_dict() for x in r])
why = A.refusal(r, [])
check("  ...done is refused, says how to state a snap, and designs no way in",
      "FAIL held:apart" in why and "split housing" not in why and "`snap`" in why, why)
cut = A.evaluate([], {"bodies": []}, measure=held_measure(
    {"ok": True, "summary": "held", "apart": {"ok": None, "text": "did not finish in 120 s"}}),
    held=True)
check("a take-apart cut short by its time limit is NOT MEASURED, never passed with the rest",
      [(x.id, x.status) for x in cut] == [("held", A.PASS), ("held:apart", A.UNMEASURED)]
      and "120 s" in cut[1].measured, [x.as_dict() for x in cut])
own = item(id="held", says="held, the lid clips on", kind="held",
           snap=[["Lid", "Box", "two hooks flex over the rim"]])
calls.clear()
A.evaluate([own], {"bodies": []}, measure=held_measure({"ok": True, "summary": "x"}), held=True)
check("a declared held item passes its snaps to the kernel",
      calls == [("held", {"snap": [["Lid", "Box", "two hooks flex over the rim"]]})], calls)
_, problems = A.normalise_item({"id": "h", "says": "x", "kind": "held", "snap": "clip"})
check("snap is a list", any("`snap` must be a list" in p for p in problems), problems)

section("Temperatures over time, and with the air solved")
HEAT = dict(id="t", says="x", kind="thermal_max", body="chip", k_w_mk=100, max_temp_c=80,
            heat=[{"body": "chip", "heat_w": 3}], transient={"duration_s": 60, "start_c": 25})
GOT = {"measured": True, "max_temp_c": 90, "mesh": {"size_mm": 2}, "heat_balance": {"closes": True},
       "bodies": [{"body": "chip", "max_temp_c": 90}, {"body": "sink", "max_temp_c": 40}],
       "transient": {"duration_s": 60, "peak_c": 90, "still_rising": False, "bodies": [
           {"body": "chip", "peak_c": 90}, {"body": "sink", "peak_c": 70}]}}


def answers(raw, got):
    one, _, _ = A.merge([], [raw])
    return A.evaluate(one, {"bodies": [{"name": "chip"}]}, measure=lambda q, **a: got, held=False)[0]


r = answers({**HEAT, "of": "sink", "max_temp_c": 60}, GOT)
check("a body is judged by its own peak, not by the hottest moment of another", r.status == A.FAIL
      and "70.00 C" in r.measured, (r.status, r.measured))
rising = {**GOT, "transient": {**GOT["transient"], "still_rising": True}}
check("still rising under the limit is NOT MEASURED; over it already, FAILS",
      answers({**HEAT, "max_temp_c": 95}, rising).status == A.UNMEASURED
      and answers(HEAT, rising).status == A.FAIL)
FLOW = dict(id="f", says="x", kind="flow_max", inlet_c=25, max_temp_c=80, of="cpu")
AIR = {"measured": True, "max_temp_c": 99, "summary": "s", "warnings": [], "bodies": [
    {"body": "cpu", "max_temp_c": 70}, {"body": "gpu", "max_temp_c": 99}]}
check("`flow_max` judges the body it names, or the hottest", answers(FLOW, AIR).status == A.PASS
      and answers({**FLOW, "of": None}, AIR).status == A.FAIL)
bad = {**AIR, "warnings": ["the flow had not settled: do not trust the numbers"]}
check("a flow that had not settled, or not converged, is NOT MEASURED",
      answers(FLOW, bad).status == A.UNMEASURED and answers(FLOW, {
          **AIR, "convergence": {"ran": True, "converged": False}}).status == A.UNMEASURED)
check("a body it did not solve is NOT MEASURED", answers({**FLOW, "of": "ram"}, AIR).status == A.UNMEASURED)
check("`flow_max` needs the inlet's temperature", "inlet_c" in answers(
    {k: v for k, v in FLOW.items() if k != "inlet_c"}, AIR).measured)

PUSH = dict(id="f", says="x", kind="flow_force", inlet_c=20, of="wing", limit_source="brief")
WIND = {"measured": True, "summary": "s", "warnings": [], "bodies": [
    {"body": "wing", "force_n": [-11.1, 0, 220.0], "drag_n": 4.24, "across_stream_n": [0, 0, 220.2]}],
    "convergence": {"bodies": [{"body": "wing", "verdict": "good", "force_good_to_n": [1.0, 0, 2.0],
                                "drag_good_to_n": 0.4, "words": "w"}]}}
check("`flow_force` judges a body's drag, its push across the stream or along an axis", all(
    answers({**PUSH, **more}, WIND).status == want for more, want in (
        ({"max_n": 5}, A.PASS), ({"max_n": 3}, A.FAIL), ({"along": "across", "min_n": 200}, A.PASS),
        ({"along": "z", "min_n": 230}, A.FAIL))))
check("  ...a limit inside the figure's own error is NOT MEASURED", answers({**PUSH, "max_n": 4.5}, WIND).status
      == A.UNMEASURED)
check("  ...and so is a body the flow has left, one not solved, a run still going, and one not settled", all(
    answers({**PUSH, "max_n": 5, **more}, {**WIND, **got}).status == A.UNMEASURED for more, got in (
        ({}, {"separated": {"bodies": ["wing"]}}), ({"of": "tail"}, {}), ({}, {"measured": False}),
        ({}, {"warnings": ["had not settled: do not trust the numbers"]}))))

LIFT = dict(id="l", says="x", kind="wing", speed_m_s=15, alpha_deg=4, limits=[
    {"of": "lift_n", "min": 10}, {"of": "drag_n", "max": 1}])
FLEW = {"measured": True, "summary": "s", "not_held": [], "estimates": [], "lift_n": 13.0, "drag_n": 0.6,
        "stall_onset": {"alpha_deg": 14.0}, "upper_bounds": ["stall_onset"],
        "points": [{"lift_n": 5.0, "not_held": []}, {"lift_n": 20.0, "not_held": ["STALLED: x"]}]}


def flown(limits, got=FLEW, **more):
    return answers({**LIFT, "limits": limits, **more}, got)


check("a wing's lift at least and drag at most pass, and say both", (r := answers(LIFT, FLEW)).status == A.PASS
      and "lift_n 13 against at least 10" in r.measured and "drag_n 0.6 against at most 1" in r.measured, r.measured)
check("  ...one broken fails", flown([{"of": "lift_n", "min": 10}, {"of": "drag_n", "max": 0.5}]).status == A.FAIL)
check("  ...an answer that does not hold is NOT MEASURED, broken or not, and says why", all(
    (r := flown([{"of": "lift_n", "min": n}], {**FLEW, "not_held": ["STALLED: rings"]})).status == A.UNMEASURED
    and "STALLED: rings" in r.measured for n in (10, 20)))
check("  ...a row of `points` rests on its own doubts", flown([{"of": "points.0.lift_n", "min": 4}]).status == A.PASS
      and flown([{"of": "points.1.lift_n", "min": 4}]).status == A.UNMEASURED)
check("  ...a stall angle is an upper bound: it can break an at-least and never meet it",
      flown([{"of": "stall_onset.alpha_deg", "min": 12}]).status == A.UNMEASURED
      and flown([{"of": "stall_onset.alpha_deg", "min": 15}]).status == A.FAIL
      and flown([{"of": "stall_onset.alpha_deg", "max": 15}]).status == A.PASS
      and flown([{"of": "stall_onset.alpha_deg", "max": 12}]).status == A.UNMEASURED)
check("  ...a name the answer has not is NOT MEASURED, with the names it has",
      "lift_n" in (r := flown([{"of": "lift", "min": 1}])).measured and r.status == A.UNMEASURED, r.measured)
check("  ...a figure of the caller's own is judged and named",
      "density_kg_m3" in (r := flown([{"of": "lift_n", "min": 1}], {**FLEW, "estimates": ["density_kg_m3"]})).measured
      and r.status == A.PASS, r.measured)
check("  ...and it needs `limits`, and takes a section by name", "limits" in flown(None).measured and answers(
    dict(id="a", says="x", kind="airfoil", section="naca0012", reynolds=1e6, limits=[{"of": "cl_max", "max": 2}]),
    {"measured": True, "summary": "s", "cl_max": 1.5}).status == A.PASS)

TOGETHER = dict(id="c", says="x", kind="coupled", duration_s=60, limits=[{"of": "heat.Pack", "max": 60}])
RAN = {"measured": True, "summary": "s", "doubts": [], "step_check": {"ran": True, "close": True},
       "limits": [{"of": "heat.Pack", "max": 60, "ok": True, "worst": 55.0, "at_s": 40.0}]}
check("`coupled` passes on its limits kept, and says the worst and when", (r := answers(TOGETHER, RAN)).status
      == A.PASS and "55 at 40 s" in r.measured, r.measured)
check("  ...fails on one broken", answers(TOGETHER, {**RAN, "limits": [
    {**RAN["limits"][0], "ok": False, "worst": 70.0}]}).status == A.FAIL)
check("  ...a doubt about the run, or a limit not reached, is NOT MEASURED", answers(
    TOGETHER, {**RAN, "doubts": ["THE STEP IS TOO COARSE"]}).status == A.UNMEASURED and answers(
    TOGETHER, {**RAN, "limits": [{**RAN["limits"][0], "ok": None, "why": "cut short"}]}).status == A.UNMEASURED)
COARSE = "THE STEP IS TOO COARSE: at half of it fast moved by 38 % of its range"
CLEAR = {**RAN["limits"][0], "doubts": []}
apart = answers(TOGETHER, {**RAN, "doubts": [COARSE], "limits": [CLEAR]})
check("  ...a doubt that bears on none of the limits does not block, and is named in the verdict",
      apart.status == A.PASS and "do not bear on these limits" in apart.measured and COARSE in apart.measured,
      (apart.status, apart.measured))
check("  ...one that bears on a limit does", answers(TOGETHER, {**RAN, "doubts": [COARSE], "limits": [
    CLEAR, {**CLEAR, "doubts": [COARSE]}]}).status == A.UNMEASURED)
BROKEN = {**CLEAR, "ok": False, "worst": 70.0}
check("  ...a limit broken with no doubt fails whatever another's doubts are", answers(
    TOGETHER, {**RAN, "doubts": [COARSE], "limits": [BROKEN, {**CLEAR, "doubts": [COARSE]}]}).status == A.FAIL)
check("  ...a limit broken on a doubtful signal is NOT MEASURED, not FAIL", answers(
    TOGETHER, {**RAN, "doubts": [COARSE], "limits": [{**BROKEN, "doubts": [COARSE]}]}).status == A.UNMEASURED)
check("  ...one broken before the run was cut short stays FAIL", answers(TOGETHER, {
    **RAN, "doubts": ["CUT SHORT at 3 s"], "limits": [{**BROKEN, "doubts": ["CUT SHORT at 3 s"]}]}).status == A.FAIL)
said = answers(TOGETHER, {**RAN, "limits": [CLEAR], "tolerances": {"step_tolerance": 0.5},
                          "set_aside": ["at half of it fast moved by 38 %"]})
check("  ...and a tolerance the item changed is said, with what it set aside", said.status == A.PASS
      and "step_tolerance 0.5" in said.measured and "set aside: at half of it" in said.measured, said.measured)
check("  ...and needs `limits`", "limits" in answers({k: v for k, v in TOGETHER.items() if k != "limits"},
                                                     RAN).measured)

CUT = "CUT SHORT at 5 of 60 s: its time limit passed. Nothing after it is known"
ROW = {"of": "heat.Pack", "max": 60, "worst": 95.0, "at_s": 4.0}
r = answers(TOGETHER, {**RAN, "limits": [{**ROW, "ok": False}], "doubts": [CUT]})
check("a limit broken before the run was cut short FAILS, and says it was cut short",
      r.status == A.FAIL and "95" in r.measured and "CUT SHORT" in r.measured, r)
r = answers(TOGETHER, {**RAN, "limits": [{**ROW, "worst": 50.0, "ok": None, "why": "x"}], "doubts": [CUT]})
check("...one kept as far as it ran is NOT MEASURED", r.status == A.UNMEASURED, r)
r = answers(TOGETHER, {**RAN, "limits": [{**ROW, "ok": False}], "doubts": [CUT, "THE STEP IS TOO COARSE"]})
check("...and so is a broken one whose numbers are in doubt", r.status == A.UNMEASURED, r)

raise SystemExit(report(min_checks=92))
