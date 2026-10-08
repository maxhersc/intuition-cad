"""llm.check_script — reject scripts that cannot run, before Fusion is involved.

The rejection cases are the actual wasted steps from a real build
(self_correction_logs/20260725_203429): a `_s` typo and two invented
`adsk.core` attributes cost four Fusion round-trips between them. The
acceptance cases are the scripts from that same run that DID work, so the
check can never start blocking valid builds.
"""

from _harness import check, report, section

import llm
from llm import check_script


def rejects(label, script, *must_contain):
    err = check_script(script)
    ok = err is not None and all(m in err for m in must_contain)
    if check(f"rejects: {label}", ok, "" if err else "(not rejected)"):
        body = err.splitlines()
        print(f"        {body[1].strip() if len(body) > 1 else err}")


def accepts(label, script):
    err = check_script(script)
    if not check(f"accepts: {label}", err is None):
        print("        " + err.replace("\n", "\n        "))


section("the wasted steps from a real run")
rejects("`_s` typo (NameError, cost a Fusion round-trip)",
        "s = root.sketches.item(0)\n"
        "_s.sketchCurves.sketchLines.addByTwoPoints(p3d(0, -40), p3d(0, 30))",
        "`_s` is not defined", "Did you mean `s`?")
rejects("adsk.core.degrees (does not exist)",
        "ri.setAngleExtent(False, adsk.core.degrees(360))",
        "adsk.core.degrees", "val_deg(360)")
rejects("adsk.core.val_deg (helper is a bare name)",
        "ri.setAngleExtent(False, adsk.core.val_deg(360))",
        "does not exist", "bare helper")

section("the silent 10x error — nested unit helpers")
# From self_correction_logs/20260726_125623 ("Design a standard coffee mug").
# mm() returns internal cm; poly()/p3d() take mm and convert themselves. The
# line below built a Ø87 x 97 mug at 8.7 x 9.7 mm and Fusion reported SUCCESS,
# so the wrong-size part flowed downstream unremarked: a 3.5 mm shell swallowed
# the 8.7 mm body, and the run then spent its last nineteen steps failing to
# fillet R2 onto a part smaller than the fillet, hit the 40-step cap and never
# reached the inspector. Every other unit mistake in the cheatsheet raises.
rejects("the mug built at a tenth of its size (poly + mm)",
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "poly(s, [(0, 0), (mm(87/2), 0), (mm(87/2), -mm(97)), (0, -mm(97))])",
        "converts twice", "TENTH", "reports SUCCESS")
rejects("p3d(mm(x)) — coordinates converted twice",
        "pt = p3d(mm(42), 0)", "converts twice", "p3d(87)")
rejects("val_mm(mm(x)) — a ValueInput built from centimetres",
        "si.insideThickness = val_mm(mm(3.5))", "converts twice")
rejects("mm(mm(x)) — a hundredth of the intended size",
        "r = mm(mm(50))", "converts twice")
rejects("val_deg(mm(x))", "ri.setAngleExtent(False, val_deg(mm(360)))",
        "converts twice")
rejects("nested in a keyword argument", "pt = p3d(0, 0, z=mm(10))",
        "converts twice")

# One mistake, one paragraph. The profile line above nests the same pair four
# times, and four identical paragraphs bury the other problems underneath.
_dup = check_script("poly(s, [(mm(1), 0), (mm(2), 0), (mm(3), -mm(4))])")
check("the same nesting is reported once, not once per occurrence",
      _dup.count("converts twice") == 1,
      f"{_dup.count('converts twice')} paragraph(s)")

section("...but the correct forms must still pass")
# The other half of the check. One that rejects every use of mm() would catch
# the bug above and be useless, so the unnested forms are held to silence.
accepts("plain millimetres in poly()",
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "poly(s, [(0, 0), (43.5, 0), (43.5, -97), (0, -97)])")
accepts("mm() as a radius, p3d() as a centre",
        "s = root.sketches.item(0)\n"
        "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(42, 0), mm(5.5))")
accepts("mm() in arithmetic outside a helper",
        "body = root.bRepBodies.item(0)\n"
        "print(body.boundingBox.maxPoint.z - mm(97))")
accepts("two helpers as siblings, not nested",
        "s = root.sketches.item(0)\n"
        "s.sketchCurves.sketchLines.addByTwoPoints(p3d(0, 0), p3d(30, 0))")
accepts("profile_of(poly(...)) — neither one converts a unit",
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "prof = profile_of(poly(s, [(0, 0), (30, 0), (30, -100), (0, -100)]))")

section("createByReal — the other silent 10x error")
# From self_correction_logs/20260727_125220, "Design a cube with dimensions
# 20mm x 20mm x 20mm". The 20 x 20 base was drawn correctly with p3d(); the
# extrude then used createByReal(20), which is 20 CENTIMETRES. Fusion built a
# 20 x 20 x 200 mm body and reported success. Both cheatsheets warned that
# createByReal takes RADIANS for an angle and said nothing about lengths.
rejects("the cube extruded 200 mm instead of 20",
        "ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal(20))",
        "200 mm, not 20 mm", "INTERNAL CENTIMETRES", "val_mm(20)")
rejects("shell thickness as a raw internal value",
        "si.insideThickness = adsk.core.ValueInput.createByReal(3)",
        "30 mm, not 3 mm")
rejects("an angle in radians", "ri.setAngleExtent(False, "
        "adsk.core.ValueInput.createByReal(360))",
        "RADIANS", "val_deg(360)")
rejects("symmetric extent", "ei.setSymmetricExtent("
        "adsk.core.ValueInput.createByReal(25), True)", "250 mm")

section("...where createByReal is CORRECT it must pass")
# The check is scoped to length/angle sinks on purpose. A blanket ban would
# reject instructions.py's own pattern-quantity code, which is a unitless count
# and the one thing createByReal is right for.
accepts("a pattern quantity is a unitless count",
        "patInput = root.features.rectangularPatternFeatures.createInput(\n"
        "    adsk.core.ObjectCollection.create(), root.xConstructionAxis,\n"
        "    adsk.fusion.PatternDistanceType.ExtentPatternDistanceType)\n"
        "patInput.quantity = adsk.core.ValueInput.createByReal(6)")
accepts("createByReal(mm(x)) has already been converted",
        "ei = root.features.extrudeFeatures.createInput(\n"
        "    root.sketches.item(0).profiles.item(0),\n"
        "    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal(mm(20)))")
accepts("a variable cannot be judged from the source",
        "h = mm(20)\n"
        "ei = root.features.extrudeFeatures.createInput(\n"
        "    root.sketches.item(0).profiles.item(0),\n"
        "    adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal(h))")

section("a stale add-in is the user's problem, not the agent's")
# check_script passes any script using FUSION_SCRIPT_GLOBALS, so Fusion
# answering NameError for one of them proves the RUNNING bridge is older than
# this checkout. Two runs burned steps on it — poly in 20260726_125623 and
# profile_of in 20260727_125220 — and the same old bridge carried the old
# rollback, so every failed script left its sketch behind.
#
# "Running", not "installed": in 20260727_125220 all three installed copies
# were byte-identical to the repo and seventeen hours OLDER than the failure.
# The files were fine; Fusion was still holding the module it had loaded
# before them. A NameError cannot tell those two apart, which is why the note
# below has to cover both and in the right order.
from llm import missing_injected_helper, stale_addin_note  # noqa: E402

check("a NameError for an injected helper is recognised",
      missing_injected_helper(
          "Traceback...\nNameError: name 'profile_of' is not defined")
      == "profile_of")
check("  ...and for poly, the other one that actually happened",
      missing_injected_helper("NameError: name 'poly' is not defined") == "poly")
check("an ordinary undefined name is NOT blamed on the add-in",
      missing_injected_helper("NameError: name 'ext' is not defined") is None)
check("a different error is not either",
      missing_injected_helper("RuntimeError: 3 : Bad index parameter") is None)
_note = stale_addin_note("profile_of")
# Order matters more than content here. Both a stale FILE and a stale LOADED
# MODULE give this NameError and cannot be told apart from it, but in the run
# that prompted this the files were byte-identical to the repo and seventeen
# hours older than the failure — Fusion was simply still holding the module it
# loaded before them. Leading with the reinstall would send the user to rewrite
# files that were already correct, and would not have fixed anything.
check("the note leads with stopping and re-running the add-in",
      _note.index("press Stop") < _note.index("install_action_runner_addin.py"))
check("  ...explaining that Fusion holds the module in memory",
      "OLD COPY LOADED" in _note and "in memory" in _note)
check("  ...and still gives the reinstall as the fallback",
      "install_action_runner_addin.py" in _note)
check("  ...warning it off a worktree, which repoints Fusion",
      "not a worktree" in _note)
check("  ...and warns the same old bridge breaks rollback",
      "predates the rollback fix" in _note)

section("other certain failures")
rejects("syntax error", "for e in body.edges\n    ec.add(e)",
        "SyntaxError", "NOT sent")
rejects("empty script", "   ", "empty")
rejects("misspelled helper", "prof = profile_off(sk)",
        "`profile_off`", "Did you mean `profile_of`?")
rejects("adsk.core.p3d", "pt = adsk.core.p3d(1, 2)", "bare helper")
rejects("undefined name in a loop body",
        "for e in body.edges:\n    ec.add(e)", "not defined")

section("a Python list where Fusion wants an ObjectCollection")
# Both logged mug builds hit this on their FIRST shell, from two different
# directions, and Fusion answers with a SWIG overload dump naming two C++
# prototypes and not the mistake. At the 60-1000 s per call this endpoint
# actually delivers, each cost the run about eight minutes.
rejects("the observed shell with a list of bodies (20260728_180258 step 7)",
        "body = root.bRepBodies.itemByName('MugBody')\n"
        "si = root.features.shellFeatures.createInput([body], False)\n"
        "si.insideThickness = val_mm(4)",
        "Python list was passed", "ObjectCollection")
rejects("the observed shell with a list of faces (20260728_164024 step 6)",
        "body = root.bRepBodies.itemByName('MugBody')\n"
        "si = root.features.shellFeatures.createInput([body.faces.item(0)], False)",
        "Python list was passed")
rejects("a tuple is the same mistake",
        "body = root.bRepBodies.item(0)\n"
        "si = root.features.shellFeatures.createInput((body,), False)",
        "Python list was passed")
# The false-positive half. Scoped to createInput and to LITERALS because
# createWithArray genuinely takes a list, and blocking it would reject the one
# correct way to build a collection in a single line.
accepts("createWithArray, where a list IS the API",
        "body = root.bRepBodies.item(0)\n"
        "fc = adsk.core.ObjectCollection.createWithArray([body])\n"
        "si = root.features.shellFeatures.createInput(fc, False)")
accepts("an extrude createInput, which takes a profile and never a collection",
        "s = root.sketches.item(0)\n"
        "ei = root.features.extrudeFeatures.createInput(profile_of(s),\n"
        "        adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "ei.setDistanceExtent(False, val_mm(20))")
accepts("a chamfer built the correct way",
        "body = root.bRepBodies.item(0)\n"
        "ec = adsk.core.ObjectCollection.create()\n"
        "for e in body.edges: ec.add(e)\n"
        "ci = root.features.chamferFeatures.createInput(ec, True)\n"
        "ci.setToEqualDistance(val_mm(0.5))")

section("scripts from that run that worked — must still pass")
accepts("user parameters", """userParams = design.userParameters
if userParams.itemByName('body_dia') is None:
    userParams.add('body_dia', val_mm(60), 'mm', 'Outer diameter at the rim')""")
accepts("sketch curves", """s = root.sketches.add(root.xZConstructionPlane)
s.sketchCurves.sketchLines.addByTwoPoints(p3d(0, 30), p3d(0, 0))
s.sketchCurves.sketchArcs.addByThreePoints(p3d(30, 0), p3d(40, -20), p3d(30, -40))""")
accepts("the revolve that finally worked", """rev = root.features.revolveFeatures
ri = rev.createInput(root.sketches.item(0).profiles.item(0), root.zConstructionAxis,
                     adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
ri.setAngleExtent(False, val_deg(360))
body = rev.add(ri).bodies.item(0)
body.name = 'MugBody'""")
accepts("shell, with a lambda arg", """body = root.bRepBodies.item(0)
top = max(body.faces, key=lambda f: (f.boundingBox.minPoint.z + f.boundingBox.maxPoint.z) / 2)
fc = adsk.core.ObjectCollection.create(); fc.add(top)
si = root.features.shellFeatures.createInput(fc, False)
si.insideThickness = val_mm(4)
root.features.shellFeatures.add(si)""")

section("constructs the name scan must not trip on")
accepts("comprehension variable", "edges = [e for e in root.bRepBodies.item(0).edges]")
accepts("the poly/profile_of helpers",
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "poly(s, [(0, 0), (30, 0), (30, 100)])\nprof = profile_of(s)")
accepts("for-loop target", "body = root.bRepBodies.item(0)\n"
                           "ec = adsk.core.ObjectCollection.create()\n"
                           "for e in body.edges:\n    ec.add(e)")
accepts("try/except with name", """try:
    x = root.bRepBodies.itemByName('A')
except Exception as exc:
    print(exc)""")
accepts("nested def and lambda", """def top_face(b):
    return max(b.faces, key=lambda f: f.boundingBox.maxPoint.z)
print(top_face(root.bRepBodies.item(0)))""")
accepts("import", "import math\nprint(math.pi)")
accepts("walrus", "if (n := root.bRepBodies.count) > 0:\n    print(n)")
accepts("tuple unpack", "a, b = 1, 2\nprint(a + b)")
accepts("augmented assign", "total = 0\n"
                            "for f in root.bRepBodies.item(0).faces:\n    total += f.area")
accepts("builtins and f-strings", """bb = root.bRepBodies.item(0).boundingBox
print(f"size {(bb.maxPoint.x - bb.minPoint.x) * 10:.1f}")
for i, b in enumerate(root.bRepBodies):
    print(i, b.name)""")

section("...including the one Python construct that binds without a Name node")
# A `match` statement puts the identifier on the PATTERN, not in a Name node,
# so _BoundNames saw nothing bound and every capture read as undefined. All
# four binding forms were rejected — valid scripts stopped before Fusion, with
# a hint invented off the builtins ("`got` is not defined. Did you mean
# `oct`?") that would send the agent after a typo it did not make.
accepts("match with a bare capture", """match root.bRepBodies.count:
    case 0:
        print("nothing built yet")
    case n:
        print(n, "bodies")""")
accepts("match with a star pattern", """names = [b.name for b in root.bRepBodies]
match names:
    case [first, *others]:
        print(first, others)""")
accepts("match with a mapping rest", """sizes = {"w": 10}
match sizes:
    case {"w": w, **rest}:
        print(w, rest)""")
accepts("match with a class pattern binding", """match root.bRepBodies.item(0):
    case object() as solid:
        print(solid)""")
accepts("match with a wildcard and an or-pattern", """match root.bRepBodies.count:
    case 0 | 1:
        print("few")
    case _:
        print("many")""")

# The other half — over-approximating what is bound must not swallow a real
# mistake made inside the same statement.
rejects("a genuine undefined name inside a match arm",
        "match root.bRepBodies.count:\n"
        "    case n:\n"
        "        print(n + missing_thing)",
        "`missing_thing` is not defined")

section("a false positive must not be able to block a build forever")
# check_script is a heuristic; Fusion is the ground truth. If the agent keeps
# insisting on a script this rejects, it has to reach Fusion — otherwise one
# bad heuristic burns the entire step cap with the script never running.
import json  # noqa: E402

import pipeline  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

REJECTED = "totally_undefined_name.doSomething()"
sent_to_fusion = []


def always_same_script(agent, prompt, image_path=None, status=None):
    return pipeline.parse_agent_output(json.dumps(
        {"thought": "I still want this", "tool": "run_script",
         "script": REJECTED}), agent)


def fake_fusion(script):
    sent_to_fusion.append(script)
    return {"status": "success", "stdout": "ran", "state": {}, "error": None}


pipeline.get_agent_decision = always_same_script
pipeline.run_script_in_fusion = fake_fusion
pipeline.emit = lambda kind, **kw: None
pipeline.MAX_BUILDER_STEPS = pipeline.PREFLIGHT_OVERRIDE_AFTER + 3

check("the script under test really is rejected",
      check_script(REJECTED) is not None)

ctx = pipeline.PipelineContext(brief="x")
ctx.requirements = {"part": "x"}
ctx.plan = {"design_intent": {}, "parameters": [], "steps": ["1. do it"]}
pipeline.run_builder("scriptBuilderAgent", ctx, "materials", None, lambda *a, **k: None)

check("the insisted-on script eventually reached Fusion", bool(sent_to_fusion),
      f"{len(sent_to_fusion)} script(s) sent")
check(f"...after exactly {pipeline.PREFLIGHT_OVERRIDE_AFTER} rejections",
      len(sent_to_fusion) == pipeline.MAX_BUILDER_STEPS - pipeline.PREFLIGHT_OVERRIDE_AFTER,
      f"{pipeline.MAX_BUILDER_STEPS} steps, "
      f"{pipeline.MAX_BUILDER_STEPS - len(sent_to_fusion)} rejected first")

# ...and the case above is the one an agent does NOT produce. The rejection
# message ends "Fix these and resend", so it sends different code every time —
# that is the instructed response. Keyed on the script text, the override then
# never left zero, and a build could die on this heuristic's verdict with
# Fusion never once consulted. Measured before the fix: 0 of 12 scripts sent.
section("...even when the agent reworks the script, as it is told to")


def run_builder_over(scripts):
    """Drive one build whose agent emits *scripts* in order. Returns what
    reached Fusion."""
    reached, seq = [], iter(scripts)

    def emit_next(agent, prompt, image_path=None, status=None):
        return pipeline.parse_agent_output(json.dumps(
            {"thought": "t", "tool": "run_script", "script": next(seq)}), agent)

    def fusion(script):
        reached.append(script)
        return {"status": "success", "stdout": "ran", "state": {}, "error": None}

    pipeline.get_agent_decision = emit_next
    pipeline.run_script_in_fusion = fusion
    c = pipeline.PipelineContext(brief="x")
    c.requirements = {"part": "x"}
    c.plan = {"design_intent": {}, "parameters": [], "steps": ["1. do it"]}
    pipeline.run_builder("scriptBuilderAgent", c, "materials", None,
                         lambda *a, **k: None, max_steps=len(scripts))
    return reached


# Same single objection every step, never the same text twice.
REWORDED = [f"x{i} = 1\nundefined_thing.do({i})" for i in range(1, 6)]
check("the reworded scripts really are all different", len(set(REWORDED)) == 5)
check("  ...and all rejected for the same reason",
      len({check_script(s) for s in REWORDED}) == 1,
      "one identical objection across five different scripts")
reworded_sent = run_builder_over(REWORDED)
check("a reworded script still reaches Fusion", bool(reworded_sent),
      f"{len(reworded_sent)}/{len(REWORDED)} sent")
check(f"  ...after {pipeline.PREFLIGHT_OVERRIDE_AFTER} rejections of that objection",
      len(reworded_sent) == len(REWORDED) - pipeline.PREFLIGHT_OVERRIDE_AFTER)

# The other half. A builder making a genuinely DIFFERENT mistake each step is
# being told something new each time, and must keep being told — overriding
# there would send known-broken scripts to Fusion for no reason.
DISTINCT = ["alpha_one.go()", "beta_two.go()", "gamma_three.go()",
            "delta_four.go()", "epsilon_five.go()"]
check("the distinct scripts really do draw distinct objections",
      len({check_script(s) for s in DISTINCT}) == 5)
check("a different mistake every step is never overridden",
      run_builder_over(DISTINCT) == [],
      "nothing broken was sent to Fusion")

# An objection already raised twice keeps counting when a second one is fixed
# alongside it — the failure mode of keying on the whole rendered message.
PAIRED = ["undefined_thing.do(1)\nother_thing.do(1)",
          "undefined_thing.do(2)\nother_thing.do(2)",
          "undefined_thing.do(3)"]
check("fixing one of two objections does not reset the other's count",
      run_builder_over(PAIRED) == [PAIRED[-1]],
      "the twice-raised objection still overrode on its third showing")

section("reading the objections back out of a rejection")
one = check_script("undefined_thing.do()")
check("a single objection parses to one entry",
      llm.preflight_objections(one) == ["`undefined_thing` is not defined."],
      str(llm.preflight_objections(one)))
two = check_script("undefined_thing.do()\nsecond_thing.do()")
check("two objections parse to two entries",
      len(llm.preflight_objections(two)) == 2)
check("  ...without the header or the footer, which are not objections",
      not any("NOT sent to Fusion" in o or "Nothing in the design" in o
              for o in llm.preflight_objections(two)))
# The syntax-error and empty-script branches return one sentence, no bullets.
check("a bulletless message is ONE objection, not none",
      len(llm.preflight_objections(check_script("def f(:"))) == 1)
check("nothing at all is no objections", llm.preflight_objections(None) == []
      and llm.preflight_objections("") == [])
check("the parser reads the format the renderer writes",
      llm.PREFLIGHT_BULLET in (check_script("undefined_thing.do()") or ""))



# ═══════════════════════════════════════════════════════════════════════════
# A Fusion PROPERTY called as a method
# ═══════════════════════════════════════════════════════════════════════════
# Run 20260728_224517 lost steps 17 AND 18 to `e.pointOnEdge(0.5)`. Fusion
# answers `TypeError: 'Point3D' object is not callable`, which names the value
# the property already returned and never the member that returned it — so the
# agent rewrote the line into a temporary variable, which is the same call, and
# spent a second step (~8 minutes) on it. Nothing here is a judgement call: a
# property has no calling convention to get right.
section("a property called as a method")

# Real definitions first, so the undefined-name check is not what fires.
DEFS = ("body = root.bRepBodies.item(0)\n"
        "s = root.sketches.item(0)\n"
        "e = body.edges.item(0)\n")

OBSERVED = DEFS + ("for e in body.edges:\n"
                   "    p = e.pointOnEdge(0.5)\n"
                   "    if p.z > 0:\n"
                   "        print(p)\n")
observed = check_script(OBSERVED)
check("the line that cost two steps is rejected before Fusion",
      observed is not None)
check("  ...naming the member, which Fusion's own message never does",
      observed is not None and "pointOnEdge" in observed)
check("  ...and saying to drop the parentheses",
      observed is not None and "no parentheses" in observed)

for call in ("body.faces()", "body.volume()", "body.boundingBox()",
             "s.profiles()", "design.userParameters()"):
    check(f"`{call}` is rejected", check_script(DEFS + f"print({call})") is not None)

# The half that matters more. A false positive here rejects a correct build,
# and every line below is real code from the logged runs or the cheatsheets.
section("...while correct property ACCESS still passes")
CORRECT = [
    "p = e.pointOnEdge\nprint(p.z)",
    "f = max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)\nprint(f.area)",
    "print(root.bRepBodies.count, body.faces.count, s.profiles.count)",
    "prof = profile_of(s)\nprint(prof)",
    "print(body.volume, body.boundingBox.minPoint.z)",
    "print(design.userParameters.itemByName('wall').expression)",
    "for f in body.faces:\n    print(f.geometry.surfaceType)",
    # `count` and `index` are Fusion properties AND real Python methods, so
    # they are deliberately not in the list — this is the script that would
    # break if someone added them.
    "print('abcabc'.count('a'))",
    "items = [1, 2, 3]\nprint(items.count(1), items.index(2))",
]
for src in CORRECT:
    problem = check_script(DEFS + src)
    check(f"still passes: {src.splitlines()[0][:58]}", problem is None,
          (problem or "").replace("\n", " ")[:110])


# ═══════════════════════════════════════════════════════════════════════════
# A member spelled a way NOTHING in this Fusion's API spells it
# ═══════════════════════════════════════════════════════════════════════════
#
# Run 20260813_233134 spent its last eleven steps inventing a shell API. Two
# of the four attempts reached for Java-style accessors that exist on no class
# anywhere (`setWallThickness`, `setRemoveFaces`) and a third for an enum class
# that does not exist (`ShellFeatureTypes`). All three reached Fusion, at a
# measured 50.8 s per builder call, and the run then died on its budget.
#
# The table is BUILT HERE rather than read off the machine. Two tests in this
# suite have already been found depending on gitignored runtime state — this
# one would pass or fail depending on whether the developer had ever run
# `fusion_api_probe.py`.
import json as _json                                              # noqa: E402
import tempfile as _tempfile                                      # noqa: E402
from pathlib import Path as _Path                                 # noqa: E402

import fusion_api_surface                                         # noqa: E402

_REAL_SURFACE = fusion_api_surface.SURFACE_PATH


def _install(classes, count_floor=True):
    """Point the surface at a synthetic table; return the temp dir to keep."""
    padded = dict(classes)
    if count_floor:
        # Past MIN_CLASSES_FOR_VOCABULARY, so `every_name` is willing to speak
        # at all. A real table is 1920 classes; the filler is what stands in
        # for the ones these cases do not name.
        for i in range(fusion_api_surface.MIN_CLASSES_FOR_VOCABULARY + 10):
            padded[f"fusion.Filler{i}"] = ([f"filler{i}"], [], [])
    table = fusion_api_surface.build_table(padded, "9.9.9")
    holder = _tempfile.TemporaryDirectory()
    path = _Path(holder.name) / "surface.json"
    path.write_text(_json.dumps(table), encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = path
    fusion_api_surface.clear_cache()
    return holder


# Only what the cases below actually touch, plus the padding above. The
# members of `DEFS` are in here deliberately: without them this fixture says
# `root.bRepBodies` does not exist, which is the partial-table failure
# MIN_CLASSES_FOR_VOCABULARY exists to prevent, arriving through the content
# of the table rather than its size.
_SHELL_API = {
    "fusion.Component": (["bRepBodies", "sketches", "features",
                          "xZConstructionPlane", "zConstructionAxis"], [], []),
    "fusion.Features": (["shellFeatures", "extrudeFeatures",
                         "revolveFeatures"], [], []),
    "fusion.BRepBodies": (["count"], ["item", "itemByName"], []),
    "fusion.BRepBody": (["edges", "faces", "volume", "boundingBox", "name"],
                        [], []),
    "fusion.BRepEdges": (["count"], ["item"], []),
    "fusion.BRepEdge": (["pointOnEdge", "boundingBox"], [], []),
    "fusion.Sketches": (["count"], ["item", "add"], []),
    "fusion.ShellFeatures": ([], ["createInput", "add", "item"], []),
    "fusion.ShellFeatureInput": (
        ["insideThickness", "outsideThickness", "shellType", "inputEntities"],
        ["cast"], []),
    "fusion.ShellTypes": ([], [], ["SharpOffsetShellType",
                                   "RoundedOffsetShellType"]),
    "fusion.BRepFace": (["geometry", "boundingBox", "area", "loops"], [], []),
    "core.Plane": (["normal", "origin"], ["cast"], []),
    "core.Point3D": (["x", "y", "z"], [], []),
    "core.ObjectCollection": (["count"], ["create", "createWithArray", "add"], []),
    "fusion.ExtrudeFeatures": ([], ["createInput", "add"], []),
    "fusion.ExtrudeFeatureInput": ([], ["setDistanceExtent"], []),
    "fusion.RemoveFeatures": ([], ["add"], []),
}

# `inp` and `face` are what the shell cases operate on; `DEFS` supplies the
# rest. Assigned from a real call so the receiver is in scope — an attribute
# reached through an UNDEFINED name is the undefined-name scan's to report.
_SHELL_DEFS = DEFS + (
    "fc = adsk.core.ObjectCollection.create()\n"
    "face = body.faces.item(0)\n"
    "inp = root.features.shellFeatures.createInput(fc, False)\n")

_holder = _install(_SHELL_API)
try:
    section("a member no class in this Fusion has — the invented shell API")
    rejects("setWallThickness (step 39 of 20260813_233134)",
            _SHELL_DEFS + "inp.setWallThickness(val_mm(4))",
            "`.setWallThickness` is not a member of ANYTHING",
            "PROPERTIES you assign")
    rejects("setRemoveFaces (step 40)",
            _SHELL_DEFS + "inp.setRemoveFaces(fc)",
            "`.setRemoveFaces` is not a member of ANYTHING")
    rejects("an enum class that does not exist (step 41)",
            _SHELL_DEFS
            + "x = adsk.fusion.ShellFeatureTypes.InsideShellType",
            "`.InsideShellType` is not a member of ANYTHING")

    # The suggestion comes from MEMBER names only. Drawn from every name, the
    # closest match to `setRemoveFaces` is the class `RemoveFeatures`, which
    # sends the agent somewhere it cannot go from the object in hand.
    _msg = check_script(_SHELL_DEFS + "inp.setRemoveFaces(fc)") or ""
    check("  ...and the near miss is a MEMBER, never a class name",
          "RemoveFeatures" not in _msg, _msg.replace("\n", " ")[:120])

    # An enum read is not an invented setter, and saying so would be advice
    # about a different mistake.
    check("  ...and the property sentence is scoped to setX/getX names",
          "PROPERTIES you assign" not in (check_script(
              _SHELL_DEFS
              + "x = adsk.fusion.ShellFeatureTypes.Inside") or ""))

    section("...and the correct shell still passes")
    for src in (
        "inp.insideThickness = val_mm(4)\n"
        "root.features.shellFeatures.add(inp)",
        "inp.shellType = adsk.fusion.ShellTypes.SharpOffsetShellType",
    ):
        accepts(src.splitlines()[-1][:58], _SHELL_DEFS + src)

    section("...and every way a valid script reaches a non-Fusion member")
    # `normal` is a REAL Fusion name in the wrong place. Catching that needs
    # the receiver's type, which this check never infers — the limit is
    # deliberate and this is what pins it.
    accepts("face.normal — a real name in the wrong place is NOT this check's",
            _SHELL_DEFS + "print(face.normal.z)")
    accepts("adsk.doEvents() — a module attribute, not a class member",
            _SHELL_DEFS + "adsk.doEvents()")
    accepts("a two-deep namespace attribute (SWIG's flattened helpers)",
            _SHELL_DEFS + "print(adsk.fusion.BRepBody_cast)")
    accepts("an imported module's members",
            "import math\nprint(math.floor(1.5), math.tau)")
    accepts("a from-import",
            "from math import floor\nprint(floor(1.5))")
    # A CLASS ATTRIBUTE, not a method. The method version of this case was
    # vacuous — a `def` is collected as a defined name anyway, so it passed
    # with the declares-a-class guard deleted outright. A class-level
    # assignment binds an `ast.Name`, which nothing else here collects, so
    # this is the shape that actually needs the guard.
    accepts("a script that declares its own class",
            "class Helper:\n"
            "    wallThicknessScale = 2\n"
            "    def wobble(self):\n        return 1\n"
            "print(Helper.wallThicknessScale, Helper().wobble())")
    accepts("a function the script defines",
            "def wobble(x):\n    return x\nprint(wobble(1))")
    accepts("an attribute the script assigns to itself",
            _SHELL_DEFS + "inp.customThing = 3\nprint(inp.customThing)")
    accepts("a builtin type's members", "print('abc'.upper().strip())")

    section("a table too small to speak for the whole API says nothing")
    _small = _install(_SHELL_API, count_floor=False)
    try:
        check("under MIN_CLASSES_FOR_VOCABULARY the check is silent",
              "not a member of ANYTHING" not in (check_script(
                  _SHELL_DEFS + "inp.setWallThickness(val_mm(4))") or ""),
              "a partial table would otherwise report every class it lacks "
              "as nonexistent")
        check("  ...and every_name is empty rather than partial",
              fusion_api_surface.load().every_name == frozenset())
    finally:
        _small.cleanup()
    _holder.cleanup()
    _holder = _install(_SHELL_API)

    section("the wrong ARGUMENT COUNT is answered with the real signature")
    # check_script cannot reject these: a `createInput` somewhere in this API
    # takes 0 positional args, another takes 4, and six take *args, so no
    # count is impossible without knowing the receiver's type. The answer has
    # to travel with the error instead — and it costs no agent call.
    _detail = {"fusion.ShellFeatures.createInput":
               "(inputEntities: ObjectCollection, isTangentChain: bool = True)"
               "|Creates a ShellFeatureInput object"}
    _table = fusion_api_surface.build_table(_SHELL_API, "9.9.9",
                                            member_detail=_detail)
    _sig_holder = _tempfile.TemporaryDirectory()
    _sig_path = _Path(_sig_holder.name) / "surface.json"
    _sig_path.write_text(_json.dumps(_table), encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = _sig_path
    fusion_api_surface.clear_cache()
    try:
        for label, err in (
            ("takes from 2 to 3 (step 47 sent five)",
             "TypeError: ShellFeatures.createInput() takes from 2 to 3 "
             "positional arguments but 5 were given"),
            ("missing 1 required (step 37 sent none)",
             "TypeError: ShellFeatures.createInput() missing 1 required "
             "positional argument: 'inputEntities'"),
        ):
            note = llm.explain_fusion_error(err)
            check(f"names the signature: {label}",
                  "inputEntities: ObjectCollection" in note
                  and "isTangentChain" in note, note[:120])
        check("  ...and a member with no recorded signature stays silent",
              llm.explain_fusion_error(
                  "TypeError: ShellFeatures.add() takes 2 positional "
                  "arguments but 3 were given") == "")
        check("  ...and a class the table never heard of stays silent",
              llm.explain_fusion_error(
                  "TypeError: Nonesuch.createInput() takes 2 positional "
                  "arguments but 3 were given") == "")
    finally:
        _sig_holder.cleanup()
finally:
    _holder.cleanup()
    fusion_api_surface.SURFACE_PATH = _REAL_SURFACE
    fusion_api_surface.clear_cache()

section("with no table at all, none of this speaks")
_absent = _tempfile.TemporaryDirectory()
try:
    fusion_api_surface.SURFACE_PATH = _Path(_absent.name) / "nothing.json"
    fusion_api_surface.clear_cache()
    accepts("the invented setter is not rejected without a table",
            _SHELL_DEFS + "inp.setWallThickness(val_mm(4))")
    check("  ...and the arity note is empty too",
          llm.explain_fusion_error(
              "TypeError: ShellFeatures.createInput() takes from 2 to 3 "
              "positional arguments but 5 were given") == "")
finally:
    _absent.cleanup()
    fusion_api_surface.SURFACE_PATH = _REAL_SURFACE
    fusion_api_surface.clear_cache()

# ═══════════════════════════════════════════════════════════════════════════
# A HELPER whose return type cannot fit the slot it was passed into
# ═══════════════════════════════════════════════════════════════════════════
#
# THE LARGEST ERROR CLASS STILL REACHING FUSION, measured by replaying every
# failed script in the logged record through this module: 18 of the 97 that
# still got through were one line, sent unchanged three times running —
#
#     s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), val_mm(30))
#
# `val_mm` returns a ValueInput, which is what a FEATURE input wants; a sketch
# radius is a plain float in internal centimetres, which is `mm`. Fusion
# answers `TypeError: in method 'SketchCircles_addByCenterRadius', argument 3
# of type 'double'` — an argument index the script does not have, because SWIG
# counts `self`, and no mention of the helper anywhere.
#
# The table is built here, like the section above, so the case does not depend
# on whether the developer has ever run `fusion_api_probe.py`.

_TYPED_API = dict(_SHELL_API)
# The receiver chain has to exist in the table too, or the vocabulary check
# fires first and every "says nothing" case below would be silent for the
# wrong reason — which is a silence that proves nothing.
_TYPED_API["fusion.Sketch"] = (["sketchCurves", "profiles", "name"], [], [])
_TYPED_API["fusion.SketchCurves"] = (["sketchCircles", "sketchLines"], [], [])
_TYPED_API["fusion.Component"] = (_SHELL_API["fusion.Component"][0]
                                  + ["someOther"], [], [])
_TYPED_API["fusion.SketchCircles"] = ([], ["addByCenterRadius"], [])
_TYPED_API["fusion.SketchLines"] = ([], ["addByTwoPoints"], [])
_TYPED_API["fusion.ExtrudeFeatureInput"] = ([], ["setDistanceExtent"], [])
_TYPED_API["fusion.UserParameters"] = ([], ["add"], [])
_TYPED_API["fusion.SomeOther"] = ([], ["add"], [])
_TYPED_DETAIL = {
    "fusion.SketchCircles.addByCenterRadius": "(centerPoint: Base, radius: float) -> adsk.fusion.SketchCircle|Adds a circle",
    "fusion.SketchLines.addByTwoPoints": "(startPoint: Base, endPoint: Base) -> adsk.fusion.SketchLine|Adds a line",
    "fusion.ExtrudeFeatureInput.setDistanceExtent": "(isSymmetric: bool, distance: ValueInput) -> bool|Sets the extent",
    # `add` disagrees across two classes, so every slot of it is undecidable —
    # the ambiguity that makes a union-over-all-classes claim unsound, present
    # on purpose so the silence below is a real result and not an empty table.
    "fusion.UserParameters.add": "(name: str, value: ValueInput) -> adsk.fusion.UserParameter|Adds one",
    # A DIFFERENT parameter name at slot 0, so `param_name`'s unanimity is
    # testable at all: with both classes calling it `name` the requirement can
    # be deleted and every check still passes.
    "fusion.SomeOther.add": "(label: str, value: float) -> bool|Adds one",
}


def _install_typed():
    padded = dict(_TYPED_API)
    for i in range(fusion_api_surface.MIN_CLASSES_FOR_VOCABULARY + 10):
        padded[f"fusion.Filler{i}"] = ([f"filler{i}"], [], [])
    table = fusion_api_surface.build_table(padded, "9.9.9",
                                           member_detail=_TYPED_DETAIL)
    holder = _tempfile.TemporaryDirectory()
    path = _Path(holder.name) / "surface.json"
    path.write_text(_json.dumps(table), encoding="utf-8")
    fusion_api_surface.SURFACE_PATH = path
    fusion_api_surface.clear_cache()
    return holder


_typed = _install_typed()

_TYPE_DEFS = ("s = root.sketches.add(root.xZConstructionPlane)\n"
              "ext = root.features.extrudeFeatures.createInput(None, 0)\n")

check("a ValueInput helper in a float slot is rejected",
      "returns a ValueInput" in (check_script(
          _TYPE_DEFS + "s.sketchCurves.sketchCircles."
          "addByCenterRadius(p3d(0, 0), val_mm(30))") or ""),
      "the logged line, sent unchanged three times in one run")
check("  ...naming the helper that belongs there",
      "Use `mm(N)`" in (check_script(
          _TYPE_DEFS + "s.sketchCurves.sketchCircles."
          "addByCenterRadius(p3d(0, 0), val_mm(30))") or ""))
check("the SAME line with mm() is accepted",
      check_script(_TYPE_DEFS + "s.sketchCurves.sketchCircles."
                   "addByCenterRadius(p3d(0, 0), mm(30))") is None,
      (check_script(_TYPE_DEFS + "s.sketchCurves.sketchCircles."
                    "addByCenterRadius(p3d(0, 0), mm(30))") or "")[:120])

# The other direction, which is the same mistake read backwards and would be
# just as silent: a plain number where Fusion wants a ValueInput.
check("a float helper in a ValueInput slot is rejected",
      "Use `val_mm(N)`" in (check_script(
          _TYPE_DEFS + "ext.setDistanceExtent(False, mm(20))") or ""),
      (check_script(_TYPE_DEFS + "ext.setDistanceExtent(False, mm(20))") or "")[:120])
check("  ...and the correct form is accepted",
      check_script(_TYPE_DEFS + "ext.setDistanceExtent(False, val_mm(20))") is None)

# SILENCE is the whole safety argument. Each of these is a slot the table
# cannot decide, and a check that spoke here would reject valid scripts.
check("an AMBIGUOUS member says nothing — two classes annotate `add` differently",
      check_script(_TYPE_DEFS + "root.someOther.add('w', mm(3))") is None,
      (check_script(_TYPE_DEFS + "root.someOther.add('w', mm(3))") or "")[:110])
check("  ...which is the quantifier the whole check rests on",
      fusion_api_surface.load().param_type("add", 1) is None)
check("  ...and a slot two classes NAME differently is undecidable too",
      fusion_api_surface.load().param_name("add", 0) is None,
      str(fusion_api_surface.load().param_name("add", 0)))
check("  ...while one they agree on is reported",
      fusion_api_surface.load().param_name("addByCenterRadius", 1) == "radius",
      str(fusion_api_surface.load().param_name("addByCenterRadius", 1)))
# Driven at the function rather than through `check_script`, because these
# snippets deliberately name things no synthetic table can carry and the
# vocabulary check would supply the silence instead — a silence that comes
# from a different check is not evidence about this one.
import ast as _ast                                                # noqa: E402


def _mismatch(src):
    return llm._helper_type_mismatch(_ast.parse(src))


def _mismatch_lit(src):
    return llm._literal_in_typed_slot(_ast.parse(src))


check("a member the table has never heard of says nothing",
      _mismatch("thing.wibbleWobble(mm(3))") == [],
      str(_mismatch("thing.wibbleWobble(mm(3))")))
check("a Base slot says nothing — p3d fits it and so might much else",
      _mismatch("x.addByTwoPoints(p3d(0, 0), p3d(10, 0))") == [],
      str(_mismatch("x.addByTwoPoints(p3d(0, 0), p3d(10, 0))")))
check("a keyword argument says nothing — only positions are decided",
      _mismatch("x.addByCenterRadius(p3d(0, 0), radius=val_mm(30))") == [],
      str(_mismatch("x.addByCenterRadius(p3d(0, 0), radius=val_mm(30))")))
check("  ...but the same call positionally IS caught",
      _mismatch("x.addByCenterRadius(p3d(0, 0), val_mm(30))") != [])
# A script that defines its own `mm` is talking about something else entirely,
# and the helper table's claim about the return type stops being true.
check("a SHADOWED helper says nothing",
      check_script("def mm(v):\n    return v\n"
                   "ext = 1\n"
                   "ext.setDistanceExtent(False, mm(20))") is None,
      (check_script("def mm(v):\n    return v\next = 1\n"
                    "ext.setDistanceExtent(False, mm(20))") or "")[:110])

# ── a bare NUMBER where the table says a number cannot go ───────────────────
# The ValueInput half is a hard TypeError. The length half is the silent 10x
# error this project calls its most expensive bug, arriving by a third route:
# `_double_conversions` covers a nested helper and `_raw_dimension_values`
# covers `createByReal` and the named sinks, and neither sees
# `addByCenterRadius(p3d(0,0), 30)` — which builds a 600 mm circle, because the
# sketch API is in internal centimetres, and Fusion reports success.
#
# NO LOGGED RUN HAS HIT EITHER. Kept anyway because a silent wrong size cannot
# appear in a failure log by construction, the claim is certain rather than
# heuristic, and the false-positive rate is what this file actually guards —
# measured at 0 across 414 known-good scripts.
# EVERY CHECK BELOW NEEDS A TYPED TABLE, and it uses the SYNTHETIC one the
# section above builds rather than the generated one. It used to tear that
# fixture down on the line before this comment and then skip itself whenever
# `fusion_api_surface.json` was absent — which is on every fresh clone, since
# that file is gitignored and made per machine. So on the machine that wrote
# this check and on CI, `_literal_in_typed_slot` had NEVER BEEN EXECUTED: the
# positive cases were skipped and, had they run, the "says nothing" cases
# would have passed vacuously against a checker that cannot speak at all.
# `tests/vacuity_sweep.py` found it — neutering the function changed nothing
# anywhere. `_TYPED_DETAIL` already carries both slots these cases need (a
# `radius: float` and a `distance: ValueInput`), so the fixture is simply kept
# until the section is done, and the skip is gone: a branch no test can fail
# on is worse than no branch.
check("a bare number in a ValueInput slot is rejected",
      "Use `val_mm(20)`" in (check_script(
          _TYPE_DEFS + "ext.setDistanceExtent(False, 20)") or ""),
      (check_script(_TYPE_DEFS + "ext.setDistanceExtent(False, 20)") or "")[:130])
_silent = check_script(_TYPE_DEFS + "s.sketchCurves.sketchCircles."
                       "addByCenterRadius(p3d(0, 0), 30)")
check("a bare number in a slot the API calls a `radius` is rejected",
      "mm(30)" in (_silent or ""), (_silent or "")[:150])
check("  ...saying what it would actually have built",
      "300 mm" in (_silent or ""), (_silent or "")[:150])
check("  ...and that nothing downstream would have caught it",
      "reports success" in (_silent or ""), (_silent or "")[:150])

# LITERALS only. A variable or a computed value might legitimately already be
# in centimetres, and rejecting those blocks valid scripts.
check("a variable in the same slot says nothing",
      _mismatch_lit("r = 3.0\nx.addByCenterRadius(p3d(0, 0), r)") == [],
      str(_mismatch_lit("r = 3.0\nx.addByCenterRadius(p3d(0, 0), r)")))
check("  ...and so does a computed one",
      _mismatch_lit("x.addByCenterRadius(p3d(0, 0), body.volume / 2)") == [])
# A slot whose name is not a length takes bare numbers perfectly ordinarily —
# a count, a ratio, a tolerance — which is why the scope is the NAME and not
# the type.
check("a numeric slot that is not a length says nothing",
      _mismatch_lit("x.addByTwoPoints(p3d(0, 0), 3)") == [],
      str(_mismatch_lit("x.addByTwoPoints(p3d(0, 0), 3)")))
check("a bool is not read as a number",
      _mismatch_lit("ext.setDistanceExtent(False, val_mm(3))") == [])

# The same slot, reached by a VARIABLE that is provably millimetres rather than
# by a literal — `_millimetres_into_raw_sink`'s half of this table. A literal
# there is `_literal_in_typed_slot`'s; this is what a builder writes after it
# has converted a parameter correctly and then forgotten the sketch API's unit.
import ast as _ast_slot  # noqa: E402

_slot_mm = check_script(
    _TYPE_DEFS + "r = design.userParameters.itemByName('r').value * 10\n"
    "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), r)")
check("a MILLIMETRE variable in a slot the API calls a `radius` is rejected",
      "`addByCenterRadius` is handed MILLIMETRES" in (_slot_mm or "")
      and "mm(...)" in (_slot_mm or ""), (_slot_mm or "")[:200])
check("  ...and wrapped in mm() it is not",
      llm._millimetres_into_raw_sink(_ast_slot.parse(
          "r = design.userParameters.itemByName('r').value * 10\n"
          "x.addByCenterRadius(p3d(0, 0), mm(r))")) == [])

_typed.cleanup()
fusion_api_surface.SURFACE_PATH = _REAL_SURFACE
fusion_api_surface.clear_cache()

# The width budget on the PUSH path. This objection's own comment has always
# said several can land in one message and the agent has to read it in full —
# and with signatures on, one of them measured 1,431 characters. Signatures
# belong on the pull path, which was asked for and cost a step.
_dump = check_script("import adsk\nx = adsk.fusion.Design.wibble") or ""
if fusion_api_surface.load() is not None:
    check("an unknown-member objection lists names, not signature blocks",
          "call  activateRootComponent," in _dump, _dump[:200])
    check("  ...so it stays under the width a rejection can afford",
          len(_dump) < 1000, f"{len(_dump)} chars")

# A PARTIAL table is worse than none, and the floor is what stops it speaking.
# `param_type` asks a question scoped to a member name rather than to a class,
# so a table missing half the API does not answer fewer questions — it answers
# them WRONGLY, reporting a slot as unanimous because the class that disagrees
# was never probed. That is the confident-rejection-of-correct-scripts failure
# `MIN_CLASSES_FOR_VOCABULARY` already exists for, and a missing-file test
# cannot see it: this one installs a real table that is simply too small.
_padless = fusion_api_surface.build_table(
    {"fusion.SketchCircles": ([], ["addByCenterRadius"], [])}, "9.9.9",
    member_detail={"fusion.SketchCircles.addByCenterRadius":
                   "(centerPoint: Base, radius: float) -> None|Adds a circle"})
_tiny = _tempfile.TemporaryDirectory()
_tiny_path = _Path(_tiny.name) / "surface.json"
_tiny_path.write_text(_json.dumps(_padless), encoding="utf-8")
fusion_api_surface.SURFACE_PATH = _tiny_path
fusion_api_surface.clear_cache()
check("a table below the class floor makes no helper claim",
      _mismatch("x.addByCenterRadius(p3d(0, 0), val_mm(30))") == [],
      str(_mismatch("x.addByCenterRadius(p3d(0, 0), val_mm(30))")))
check("  ...nor a literal one",
      _mismatch_lit("x.addByCenterRadius(p3d(0, 0), 30)") == [],
      str(_mismatch_lit("x.addByCenterRadius(p3d(0, 0), 30)")))
check("  ...though the same table WOULD decide the slot if asked directly",
      fusion_api_surface.load().param_type("addByCenterRadius", 1) == "float",
      "so the silence above is the floor, not an empty table")
_tiny.cleanup()
fusion_api_surface.SURFACE_PATH = _REAL_SURFACE
fusion_api_surface.clear_cache()

# Without a table there is no claim to make at all — the degradation every
# reader of the surface owes: a machine that has never run the probe behaves
# exactly as this file did before the table existed.
with _tempfile.TemporaryDirectory() as _tmp:
    fusion_api_surface.SURFACE_PATH = _Path(_tmp) / "absent.json"
    fusion_api_surface.clear_cache()
    check("with no table the helper check is silent",
          check_script("s = 1\ns.sketchCurves.sketchCircles."
                       "addByCenterRadius(p3d(0, 0), val_mm(30))") is None)
fusion_api_surface.SURFACE_PATH = _REAL_SURFACE
fusion_api_surface.clear_cache()


# ═══════════════════════════════════════════════════════════════════════════
# The sketch had no topology check at all
#
# `check_script` could reject a nested unit conversion, a property called as a
# method, a list where an ObjectCollection belongs and a member this Fusion
# does not have — and said NOTHING about whether the curves a script draws
# actually close. A hand-written addByTwoPoints chain with one endpoint off
# passed preflight and died in Fusion with "RuntimeError: 3 : Bad index
# parameter", which names neither the sketch nor the gap.
# ═══════════════════════════════════════════════════════════════════════════

section("a hand-drawn loop that does not close")

_CLOSED = """
s = root.sketches.add(root.xYConstructionPlane)
L = s.sketchCurves.sketchLines
L.addByTwoPoints(p3d(0, 0), p3d(30, 0))
L.addByTwoPoints(p3d(30, 0), p3d(30, 40))
L.addByTwoPoints(p3d(30, 40), p3d(0, 0))
prof = profile_of(s)
"""
check("a loop that really closes is accepted", check_script(_CLOSED) is None,
      (check_script(_CLOSED) or "")[:200])
_OPEN = _CLOSED.replace("p3d(30, 40), p3d(0, 0))", "p3d(30, 41), p3d(0, 0))")
_msg = check_script(_OPEN) or ""
check("one endpoint a millimetre out is rejected", "do not close" in _msg, _msg[:200])
check("  ...naming the sketch and the loose ends",
      "`s`" in _msg and "(30, 40)" in _msg and "(30, 41)" in _msg, _msg[:260])
check("  ...and warning against the corner-to-corner 'fix' that made the cone",
      "do NOT add a line across the shape" in _msg, _msg[:400])

# THE SCOPE IS WHAT MAKES THIS SAFE. An open chain is not by itself a mistake:
# a sweep PATH is deliberately open, and the cheatsheet's own SWEEP recipe
# draws one. Only a sketch the script ASKS FOR A PROFILE is judged.
_PATH = """
s = root.sketches.add(root.xZConstructionPlane)
L = s.sketchCurves.sketchLines
L.addByTwoPoints(p3d(0, 0), p3d(30, 0))
L.addByTwoPoints(p3d(30, 0), p3d(30, 40))
"""
check("an open SWEEP PATH is not a defect and says nothing",
      check_script(_PATH) is None, (check_script(_PATH) or "")[:200])
check("  ...and the same chain IS judged once a profile is asked of it",
      check_script(_PATH + "prof = profile_of(s)\n") is not None)
check("  ...including through `s.profiles`, not only profile_of()",
      check_script(_PATH + "n = s.profiles.count\n") is not None)

# Four more ways it stays quiet, each a case genuinely not decidable here.
_VAR = _OPEN.replace("p3d(30, 41)", "p3d(30, top)").replace(
    "s = root.sketches", "top = 40\ns = root.sketches")
check("a coordinate that is not a literal says nothing",
      check_script(_VAR) is None, (check_script(_VAR) or "")[:200])
_CIRCLE = _OPEN.replace("prof = profile_of(s)",
                        "s.sketchCurves.sketchCircles.addByCenterRadius("
                        "p3d(0, 0), mm(5))\nprof = profile_of(s)")
check("another curve on the same sketch says nothing",
      check_script(_CIRCLE) is None, (check_script(_CIRCLE) or "")[:200])
_POLY = _OPEN.replace("prof = profile_of(s)",
                      "poly(s, [(0, 0), (5, 0), (5, 5)])\nprof = profile_of(s)")
check("a loop helper on the same sketch says nothing — it closes its own",
      check_script(_POLY) is None, (check_script(_POLY) or "")[:200])
# Two separate closed loops are a washer, not a defect: what is reported is a
# point of ODD degree, never a count of regions.
_WASHER = """
s = root.sketches.add(root.xYConstructionPlane)
L = s.sketchCurves.sketchLines
L.addByTwoPoints(p3d(0, 0), p3d(30, 0))
L.addByTwoPoints(p3d(30, 0), p3d(30, 30))
L.addByTwoPoints(p3d(30, 30), p3d(0, 0))
L.addByTwoPoints(p3d(5, 5), p3d(10, 5))
L.addByTwoPoints(p3d(10, 5), p3d(10, 10))
L.addByTwoPoints(p3d(10, 10), p3d(5, 5))
prof = profile_of(s)
"""
check("two separate closed loops are a washer, not a defect",
      check_script(_WASHER) is None, (check_script(_WASHER) or "")[:200])
# And two loops meeting AT a vertex, where that point is the end of FOUR
# curves. Both loops are closed and Fusion makes two profiles; a check written
# as "every point is the end of exactly two" reports it, which is a fault
# reported in correct work. That mutation was MISSED until this case existed.
_TOUCHING = """
s = root.sketches.add(root.xYConstructionPlane)
L = s.sketchCurves.sketchLines
L.addByTwoPoints(p3d(0, 0), p3d(10, 0))
L.addByTwoPoints(p3d(10, 0), p3d(10, 10))
L.addByTwoPoints(p3d(10, 10), p3d(0, 0))
L.addByTwoPoints(p3d(10, 10), p3d(20, 10))
L.addByTwoPoints(p3d(20, 10), p3d(20, 20))
L.addByTwoPoints(p3d(20, 20), p3d(10, 10))
prof = profile_of(s)
"""
check("two closed loops meeting at one vertex are not a defect either",
      check_script(_TOUCHING) is None, (check_script(_TOUCHING) or "")[:200])
# An arc joins two points like a line does, so a loop that mixes them closes.
_MIXED = """
s = root.sketches.add(root.xZConstructionPlane)
L = s.sketchCurves.sketchLines
s.sketchCurves.sketchArcs.addByThreePoints(p3d(30, 0), p3d(34, -50), p3d(30, -100))
L.addByTwoPoints(p3d(30, -100), p3d(0, -100))
L.addByTwoPoints(p3d(0, -100), p3d(0, 0))
L.addByTwoPoints(p3d(0, 0), p3d(30, 0))
prof = profile_of(s)
"""
check("a loop mixing lines and an arc closes and is accepted",
      check_script(_MIXED) is None, (check_script(_MIXED) or "")[:200])
check("  ...and the same loop with the arc's end moved is rejected",
      check_script(_MIXED.replace("p3d(30, -100))", "p3d(31, -100))"))
      is not None)


section("a sketch fillet radius, and a list where a collection belongs")

# addFillet reads its radius in Fusion's INTERNAL CENTIMETRES, like
# createByReal and unlike val_mm, so the millimetre figure builds a corner ten
# times too big and Fusion reports success.
_msg = check_script("arcs = 1\narcs.addFillet(1, 2, 3, 4, 6)") or ""
check("a raw number as a sketch fillet radius is rejected",
      "addFillet" in _msg and "INTERNAL" in _msg, _msg[:220])
check("  ...saying what it really builds and what to write instead",
      "R60 mm" in _msg and "mm(6)" in _msg, _msg[:260])
check("  ...and pointing at the helper that needs no such call",
      "round_poly()" in _msg, _msg[:300])
check("the same call through mm() says nothing",
      check_script("arcs = 1\narcs.addFillet(1, 2, 3, 4, mm(6))") is None)

_msg = check_script("s = 1\ns.sketchCurves.sketchFittedSplines.add("
                    "[p3d(0, 0), p3d(5, 5)])") or ""
check("a list into sketchFittedSplines.add is rejected",
      "ObjectCollection" in _msg, _msg[:220])
check("  ...showing the two lines that build one",
      "ObjectCollection.create()" in _msg and "pts.add" in _msg, _msg[:300])
check("a collection built properly says nothing",
      check_script("s = 1\npts = adsk.core.ObjectCollection.create()\n"
                   "pts.add(p3d(0, 0))\n"
                   "s.sketchCurves.sketchFittedSplines.add(pts)") is None)
# Scoped to that ONE member, as _list_for_object_collection is to createInput:
# a bare `add` takes an item everywhere else in the API. A REAL member name
# here, not an invented one — `c.someCollection` used to stand in for "some
# other add()", and it passed only because no generated surface table was
# ever present when this ran: once one is (`fusion_api_probe.py`, an
# ordinary thing to have done on a machine with Fusion installed),
# `_unknown_member_names` correctly refuses a receiver spelled a way no
# class in the API spells it, and this case failed for a reason that had
# nothing to do with what it was testing.
check("a list into some other add() says nothing",
      check_script("coll = adsk.core.ObjectCollection.create()\n"
                   "coll.add([1, 2])") is None)


section("a parameter's .value into a helper — the fourth silent 10x route")
# 20260905_205055, "Design a lemon squeezer": the builder read its own
# parameters back and handed them to the helpers, and Fusion reported SUCCESS
# on a handle a tenth of its designed size — `Handle created: length 8.0 mm,
# diameter 3.0 mm` for a plan asking 80 and 30. It then spent steps 22-27
# deleting and rebuilding the handle without ever finding the cause, because
# nothing told it `.value` is Fusion's internal CENTIMETRES.
#
# Measured over the whole logged record before shipping: 45 scripts across 13
# runs do this, 11 of them recorded by Fusion as SUCCESS. Zero of the 91
# known-good scripts in the corpus below are rejected by it.
#: Just enough to bind the names these snippets use, so an acceptance case
#: can only ever fail on the check under test.
_PARAM_DEFS = ("s = root.sketches.item(0)\n"
               "ei = root.features.extrudeFeatures.createInput(\n"
               "    profile_of(s), "
               "adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n")

_LOGGED = (_PARAM_DEFS + "handle_dia = design.userParameters.itemByName('handle_dia').value\n"
           "handle_length = design.userParameters.itemByName('handle_length').value\n"
           "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), "
           "mm(handle_dia / 2))\n"
           "ei.setDistanceExtent(False, val_mm(handle_length))\n")
rejects("the logged shape — a parameter read back and passed to mm()",
        _LOGGED, "INTERNAL", "CENTIMETRES", "p.value * 10")

rejects("and inline, with no variable in between",
        "ei.setDistanceExtent(False, "
        "val_mm(design.userParameters.itemByName('h').value))",
        "CENTIMETRES")

# THE CORRECTED FORM IS THE ONE SHAPE THAT MUST NEVER BE REPORTED, and it is
# excluded at BOTH ends — at the assignment and at the call — because a script
# writes it either way. Reporting it would be a fault found in correct work.
accepts("the conversion done at the assignment",
        _PARAM_DEFS + "d = design.userParameters.itemByName('d').value * 10\n"
        "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), mm(d / 2))")
accepts("the conversion done at the call",
        _PARAM_DEFS + "d = design.userParameters.itemByName('d').value\n"
        "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), "
        "mm(d * 10 / 2))")
accepts("the conversion done inline",
        _PARAM_DEFS + "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), "
        "mm(design.userParameters.itemByName('d').value * 10))")
# A centimetre value used AS centimetres is not this bug. Only the crossing
# into a helper is, so a script that merely reads one is left alone.
accepts("a parameter read back and never handed to a helper",
        "d = design.userParameters.itemByName('d').value\n"
        "print('width', d * 10)\n"
        "r = d / 2.0")
accepts("`.expression`, which is the string and not the number",
        "e = design.userParameters.itemByName('d').expression\n"
        "print(e)")
# `.value` is an ordinary word — an Attribute and a ValueInput both have one —
# so the taint is scoped to a receiver that names a PARAMETER collection. A
# bare `.value` says nothing about units and must stay silent.
accepts("a `.value` that is not a parameter's",
        _PARAM_DEFS + "v = root.attributes.itemByName('g', 'k').value\n"
        "ei.setDistanceExtent(False, val_mm(v))")
accepts("the millimetre figure from the plan, which is what the sheet teaches",
        _PARAM_DEFS + "s.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), mm(30 / 2))")


section("millimetres handed to a constructor that takes CENTIMETRES — the fifth route")
# 20260911_101623, "Design a small hinged box with a lid that opens": the
# builder converted its parameters CORRECTLY — `.value * 10.0`, inside a little
# helper — and then handed the millimetres to adsk.core.Point3D.create, which
# takes internal centimetres. Fusion built an 80 x 60 lid 800 x 600 mm and the
# script printed `LidBlank created: 80.0 x 60.0 x 2.0 mm` — SUCCESS. Step 11 of
# the same run did it with the wall and the cavity, and `20260825_231559` did
# it with a handle's attachment points, then searched the mug for edges ten
# times further out than it reaches, which is how it found none.
#
# Measured before shipping: 7 logged scripts across 3 runs, every one a real
# mistake read by hand, two of them recorded by Fusion as SUCCESS. Zero of the
# 97 known-good scripts in the corpus at the end of this module.
import ast as _ast_raw  # noqa: E402


def _raw(code):
    return llm._millimetres_into_raw_sink(_ast_raw.parse(code))


_READ = "design.userParameters.itemByName('{}').value"
_LID = ("import adsk.core, adsk.fusion\n"
        "def pmm(name):\n"
        "    return design.userParameters.itemByName(name).value * 10.0\n"
        "length = pmm('length')\n"
        "width = pmm('width')\n"
        "sketch = root.sketches.add(root.xYConstructionPlane)\n"
        "lines = sketch.sketchCurves.sketchLines\n"
        "p0 = adsk.core.Point3D.create(0, 0, 0)\n"
        "p1 = adsk.core.Point3D.create(length, 0, 0)\n"
        "p2 = adsk.core.Point3D.create(length, width, 0)\n"
        "lines.addByTwoPoints(p0, p1)\n"
        "lines.addByTwoPoints(p1, p2)\n"
        "print('LidBlank created: {} x {} mm'.format(length, width))\n")
rejects("the logged shape — `.value * 10` through a helper, into Point3D.create",
        _LID, "`Point3D.create` is handed MILLIMETRES", "`length`", "`width`",
        "what `pmm()` returns", "CENTIMETRES", "TEN TIMES", "p3d(")
# One mistake, one paragraph — the rule `_double_conversions` already follows.
check("  ...as ONE objection naming both arguments, not one per argument",
      len(_raw(_LID)) == 1, str(_raw(_LID))[:200])
rejects("the step before it — a SUM of two millimetre figures",
        f"wall = {_READ.format('wall')} * 10\n"
        f"inner = {_READ.format('inner')} * 10\n"
        "p = adsk.core.Point3D.create(wall + inner, wall, 0.0)",
        "`wall + inner`")
rejects("a reading converted inline, with no variable in between",
        f"p = adsk.core.Point3D.create({_READ.format('x')} * 10, 0, 0)",
        "Point3D.create")
rejects("half a millimetre figure is still millimetres",
        f"d = {_READ.format('d')} * 10\n"
        "r = d / 2\n"
        "c = adsk.core.Point3D.create(r, 0, 0)", "`r`")
rejects("into createByReal, which takes the same centimetres",
        _PARAM_DEFS + f"h = {_READ.format('h')} * 10\n"
        "ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal(h))",
        "`ValueInput.createByReal` is handed MILLIMETRES", "val_mm(")
rejects("into Point2D.create",
        f"x = {_READ.format('x')} * 10\np = adsk.core.Point2D.create(x, 0)",
        "Point2D.create")
rejects("reached through an alias for the class",
        f"P = adsk.core.Point3D\nx = {_READ.format('x')} * 10\n"
        "p = P.create(x, 0, 0)", "Point3D.create")
rejects("reached through an import",
        f"from adsk.core import Point3D\nx = {_READ.format('x')} * 10\n"
        "p = Point3D.create(x, 0, 0)", "Point3D.create")
rejects("and by keyword", f"x = {_READ.format('x')} * 10\n"
        "p = adsk.core.Point3D.create(x=x, y=0, z=0)", "Point3D.create")

# The second source, and it is weaker on purpose. A name the script hands to
# p3d() is millimetres by the script's OWN statement, so using it raw as
# centimetres as well means ONE of the two uses is wrong — and nothing here can
# say which. The message says exactly that much. No logged run has hit it.
_HELPER_IN = ("w = 80\n"
              "s = root.sketches.add(root.xYConstructionPlane)\n"
              "s.sketchCurves.sketchLines.addTwoPointRectangle("
              "p3d(0, 0), p3d(w, 40))\n"
              "corner = adsk.core.Point3D.create(w, 0, 0)\n")
rejects("a name the script hands to p3d() is millimetres by its own statement",
        _HELPER_IN, "`w` goes into `p3d()`", "One of the two uses")
check("  ...and the message does NOT claim to know which use is wrong",
      "TEN TIMES too big and" not in (check_script(_HELPER_IN) or ""),
      (check_script(_HELPER_IN) or "")[:200])
rejects("  ...and so is one inside a poly() point list",
        "h = 97\ns = root.sketches.add(root.xZConstructionPlane)\n"
        "poly(s, [(0, 0), (40, 0), (40, -h), (0, -h)])\n"
        "top = adsk.core.Point3D.create(0, 0, h)\n", "`h` goes into `poly()`")
rejects("  ...and one reaching the helper through a half, an offset, a factor",
        "w = 80\nh = 30\nq = p3d(w / 2 + 5, 0, h * 0.5)\n"
        "p = adsk.core.Point3D.create(w, 0, h)\n", "`w` goes into", "`h` goes into")
rejects("a reading multiplied by ten on a LATER line is millimetres too",
        f"x = {_READ.format('x')}\ny = x * 10\n"
        "p = adsk.core.Point3D.create(y, 0, 0)", "`y`")
rejects("a point on a circle — a length times a cosine is still that length",
        "import math\n"
        f"r = {_READ.format('r')} * 10\n"
        "p = adsk.core.Point3D.create(r * math.cos(0.5), 0, 0)", "math.cos")
# A function PARAMETER is a different variable from a module-level name that
# happens to share it — the ordinary shape of a script with a helper in it.
# Reading the two as one would report correct centimetre code.
check("a parameter shadowing a millimetre name is a different variable",
      _raw(f"x = {_READ.format('x')} * 10\n"
           "def corner(x):\n"
           "    return adsk.core.Point3D.create(x, 0, 0)\n"
           "c = corner(mm(x))") == [],
      str(_raw(f"x = {_READ.format('x')} * 10\n"
               "def corner(x):\n"
               "    return adsk.core.Point3D.create(x, 0, 0)\n"
               "c = corner(mm(x))")))
check("a script that binds its own `Point3D` to something else says nothing",
      _raw("def make():\n    return None\n"
           f"Point3D = make()\nx = {_READ.format('x')} * 10\n"
           "p = Point3D.create(x, 0, 0)") == [])

# THE CORRECTED FORMS ARE THE SHAPES THAT MUST NEVER BE REPORTED, and a script
# writes every one of them. Each is a way of getting the unit right.
accepts("p3d() with the millimetres, which is what the sheet teaches",
        f"x = {_READ.format('x')} * 10\np = p3d(x, 0, 0)")
accepts("Point3D.create with the millimetres divided by ten",
        f"x = {_READ.format('x')} * 10\np = adsk.core.Point3D.create(x / 10, 0, 0)")
accepts("  ...or multiplied by a tenth",
        f"x = {_READ.format('x')} * 10\np = adsk.core.Point3D.create(x * 0.1, 0, 0)")
accepts("  ...or a diameter halved and converted in one division",
        f"d = {_READ.format('d')} * 10\np = adsk.core.Point3D.create(d / 20, 0, 0)")
accepts("  ...or wrapped in mm()",
        f"x = {_READ.format('x')} * 10\np = adsk.core.Point3D.create(mm(x), 0, 0)")
accepts("the run's own extrude line, which divided by ten on the way in",
        _PARAM_DEFS + f"t = {_READ.format('t')} * 10.0\n"
        "ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal(t / 10.0))")
accepts("a raw `.value`, which is ALREADY centimetres, into Point3D.create",
        f"x = {_READ.format('x')}\np = adsk.core.Point3D.create(x, 0, 0)")
# A vector is as often a DIRECTION as a translation, and a direction has no
# scale to get wrong — so Vector3D is not a sink.
accepts("a vector, which may only be a direction",
        f"x = {_READ.format('x')} * 10\nv = adsk.core.Vector3D.create(x, 0, 0)")
accepts("a ratio of two millimetre figures, which has no unit at all",
        f"a = {_READ.format('a')} * 10\nb = {_READ.format('b')} * 10\n"
        "v = adsk.core.ValueInput.createByReal(a / b)")
accepts("a coordinate read off Fusion's own geometry, which is centimetres",
        "b = root.bRepBodies.item(0).boundingBox\n"
        "p = adsk.core.Point3D.create(b.maxPoint.x, 0, 0)")
# Only a name bound EXACTLY ONCE has a single value to reason about.
accepts("a name bound twice — here converted back — says nothing",
        f"x = {_READ.format('x')} * 10\nx = x / 10\n"
        "p = adsk.core.Point3D.create(x, 0, 0)")
accepts("a helper function that does not ALWAYS return millimetres says nothing",
        "def f(n, raw):\n"
        "    if raw:\n"
        "        return design.userParameters.itemByName(n).value\n"
        "    return design.userParameters.itemByName(n).value * 10\n"
        "p = adsk.core.Point3D.create(f('x', True), 0, 0)")
accepts("a zero handed to p3d(), which is the same length in every unit",
        "z = 0\nq = p3d(10, 0, z)\np = adsk.core.Point3D.create(1, 0, z)")
# A centimetre reading handed to a helper is `_parameter_value_into_helper`'s
# to report, and it does. Reading that same name as "millimetres by the
# script's own statement" would blame the correct Point3D.create line for the
# helper's mistake.
check("a centimetre reading handed to p3d() is left to the check that owns it",
      _raw(f"d = {_READ.format('d')}\nc = p3d(d, 0)\n"
           "p = adsk.core.Point3D.create(d, 0, 0)") == [],
      str(_raw(f"d = {_READ.format('d')}\nc = p3d(d, 0)\n"
               "p = adsk.core.Point3D.create(d, 0, 0)")))


section("a script whose only fault is how the text was WRAPPED")
# Ten logged rejections — 7 and 3 — were a whole agent call at the 50-1000 s
# this endpoint measures, spent on an escaping artifact rather than on the
# script. `normalise_script` repairs only what does not parse as sent and only
# keeps a repair that does, so nothing that runs today is touched.
_ESCAPED = ("\\n# 20260905_205055 step 27 arrived exactly like this"
            "\\nbody = root.bRepBodies.itemByName('Plunger')\\nprint(body)")
_repaired, _note = llm.normalise_script(_ESCAPED)
check("a script whose newlines are still the characters \\n is repaired",
      _note is not None and check_script(_repaired) is None,
      f"{_note} / {(check_script(_repaired) or '')[:80]}")
check("  ...and the note says what was done to it",
      "\\n" in (_note or ""), _note)
check("  ...and it does not parse as sent, so nothing correct was rewritten",
      check_script(_ESCAPED) is not None)

_INDENTED = ("a = design.userParameters\n"
             "  b = a.itemByName('w')\n"
             "  print(b)\n")
_flat, _note = llm.normalise_script(_INDENTED)
check("a script indented from the second line on is repaired",
      _note is not None and check_script(_flat) is None,
      f"{_note} / {(check_script(_flat) or '')[:80]}")
_ALL_IN = "    a = root.bRepBodies\n    print(a.count)\n"
check("so is one indented from the first",
      llm.normalise_script(_ALL_IN)[1] is not None)

# THE GUARD IS THE WHOLE DESIGN. A script that parses is returned byte for
# byte, and a script that is genuinely wrong is left for check_script to
# describe precisely — guessing at a missing colon would be the silent rewrite
# this is careful not to be.
_FINE = "body = root.bRepBodies.item(0)\nprint(body.name)\n"
check("a script that already parses is untouched",
      llm.normalise_script(_FINE) == (_FINE, None))
# A valid indented BLOCK, which flattening would silently change the meaning
# of. This one is safe twice over — the flattened text does not parse either,
# so the repair is discarded — and it is here because that is the shape a
# reader will worry about.
_BLOCK = ("if root.bRepBodies.count:\n"
          "    body = root.bRepBodies.item(0)\n"
          "    print(body.name)\n")
check("  ...including a valid indented BLOCK, which flattening would break",
      llm.normalise_script(_BLOCK) == (_BLOCK, None),
      repr(llm.normalise_script(_BLOCK)[0][:60]))
# THE CASE THE EARLY RETURN ACTUALLY EXISTS FOR, and the only one that catches
# its removal. A bracket continuation is valid AND stays valid dedented, so
# every other guard here lets it through: without the early return this script
# is rewritten and the run log carries a note claiming a repair on a script
# that was never broken. Nothing downstream could then tell a real repair from
# a rewrite, which is the whole property this function is trading on.
_CONTINUED = ("coll = adsk.core.ObjectCollection.create(\n"
              "    body,\n"
              "    True)\n")
check("  ...and a bracket continuation, which stays valid when flattened",
      llm.normalise_script(_CONTINUED) == (_CONTINUED, None),
      f"{llm.normalise_script(_CONTINUED)[1]}")
check("a genuinely broken script is left alone for check_script to explain",
      llm.normalise_script("if True\n    print(1)\n") == (
          "if True\n    print(1)\n", None))
check("an empty script is left alone", llm.normalise_script("") == ("", None))
# A one-line broken script has no lines after the first for the dedent to
# measure. Without its empty guard `min()` raises and the whole run dies
# trying to repair the script that was going to be rejected anyway.
check("a ONE-LINE broken script is left alone rather than crashing the run",
      llm.normalise_script("if True") == ("if True", None))
# The escaped-AND-indented shape, which is why unescaping runs first and on
# its own rather than as one entry in a list of alternatives.
_BOTH = "\\nbody = root.bRepBodies.item(0)\\n  print(body.name)"
_both_fixed, _both_note = llm.normalise_script(_BOTH)
check("a script that arrived escaped AND indented is repaired for both",
      _both_note is not None and check_script(_both_fixed) is None,
      f"{_both_note} / {(check_script(_both_fixed) or '')[:70]}")
check("  ...and the note names both, so the record says what happened",
      "\\n" in (_both_note or "") and "indented" in (_both_note or ""),
      _both_note)
# Repairing must never change a TOKEN. Every transformation is pure
# re-formatting, so the repaired script has to PARSE TO THE SAME TREE — which
# is the assertion that separates this from a rewrite.
import ast as _ast2  # noqa: E402
check("the repair changes formatting only — the parse tree is identical",
      _ast2.dump(_ast2.parse(_repaired))
      == _ast2.dump(_ast2.parse(_ESCAPED.replace("\\n", "\n"))))
check("  ...and the same holds for the indented shape",
      _ast2.dump(_ast2.parse(_flat))
      == _ast2.dump(_ast2.parse("a = design.userParameters\n"
                                "b = a.itemByName('w')\nprint(b)\n")))


section("a parameter declared 'mm' and written in createByReal — the sixth route")
# 20260912_013504, "Create a small hinged box with a lid that opens". Its step
# 53 wiped the document and its step 54 rewrote the whole parameter table by
# hand, nine lines of:
#
#     params.add('body_length', adsk.core.ValueInput.createByReal(60),
#                'mm', 'Outer length of the box body along X')
#
# createByReal takes Fusion's INTERNAL CENTIMETRES and the 'mm' argument only
# sets how the parameter is DISPLAYED. So the table came out `body_length =
# 600 mm`, `body_height = 300`, `hinge_pin_dia = 40`, Fusion reported success,
# and the state printed those back FAITHFULLY — a correct report of the wrong
# numbers, which is why nothing downstream said a word.
#
# What makes it the most expensive route yet is that the damage outlives its
# own step. `BoxBody` was built by a catalog action from literal slot values
# and came out correctly 60 x 40 x 30; the Lid was built by a hand-written
# script that read `body_height` and multiplied by ten ENTIRELY CORRECTLY, and
# landed 596 x 398 x 20 at z=300. The script that built the wrong lid contains
# no mistake at all.
#
# Measured before shipping: 1 script in the 922 that parse in the whole logged
# record — that one, which Fusion recorded as `success`. Zero of the 97
# known-good scripts in the corpus at the end of this module.
import ast as _ast_u  # noqa: E402


def _unit(code):
    return llm._unit_declared_raw_value(_ast_u.parse(code))


_ADD = "params.add('{}', adsk.core.ValueInput.createByReal({}), '{}', 'c')"
rejects("the logged shape — a 'mm' parameter written in createByReal",
        _ADD.format("body_length", 60, "mm"),
        "createByReal(N), 'mm'", "10x what was written",
        "INTERNAL CENTIMETRES", "only sets how the parameter is DISPLAYED",
        "body_length 60->600", "val_mm(60)")
# ONE objection for one mistake made nine times, because `_condense_error`
# truncates from the FRONT: nine bullets would hand the builder the tail of the
# last one and none of the diagnosis. The rule `_double_conversions` follows.
_NINE = "\n".join(
    _ADD.format(n, v, "mm") for n, v in
    (("body_length", 60), ("body_width", 40), ("body_height", 30),
     ("wall_thickness", 2), ("lid_clearance", 0.2), ("lid_length", 59.6),
     ("lid_width", 39.8), ("lid_thickness", 2), ("hinge_pin_dia", 4)))
_nine = _unit(_NINE)
check("  ...as ONE objection for all nine, not one per parameter",
      len(_nine) == 1, f"{len(_nine)} objections")
check("  ...naming how many it found, and the first few by name",
      len(_nine) == 1 and "9 parameter(s) in mm" in _nine[0]
      and "body_length 60->600" in _nine[0] and "and 5 more" in _nine[0],
      (_nine[0][:200] if _nine else "(no objection at all)"))
# The property, not the wording: the whole rejection has to survive
# `ERROR_PREVIEW_CHARS`, or the builder is handed the tail of it. This is what
# growing the catalog did to the unknown-action message.
_nine_msg = check_script(_NINE)
check("  ...and the whole rejection fits inside ERROR_PREVIEW_CHARS",
      _nine_msg is not None and len(_nine_msg) <= llm.ERROR_PREVIEW_CHARS,
      f"{len(_nine_msg or '')} chars against {llm.ERROR_PREVIEW_CHARS}")
rejects("an angle parameter is the same mistake in radians",
        _ADD.format("lid_swing", 45, "deg"),
        "INTERNAL RADIANS", "val_deg(45)")
rejects("a metre parameter, so the factor is not hardcoded at ten",
        _ADD.format("span", 2, "m"), "0.01x what was written")
rejects("addCustomParameter, the only other member of this shape",
        "inp.addCustomParameter('d', 'Depth', "
        "adsk.core.ValueInput.createByReal(12), 'mm', True)",
        "createByReal(N), 'mm'", "val_mm(12)")

section("...and it stays silent wherever createByReal is already right")
# createByReal IS the internal unit, so a parameter declared in it is correct
# and must not be reported. This is the unitless-count case
# `_raw_dimension_values` is careful about, met one member over.
#
# Driven through the real check_script rather than the check alone, so every
# one of these is asserted to reach Fusion — which means each snippet carries
# the binding it needs, or the undefined-name scan would reject it for an
# unrelated reason and the case would pass for the wrong one.
_P = "params = design.userParameters\n"
accepts("a 'cm' parameter — createByReal is already centimetres",
        _P + _ADD.format("body_length", 6, "cm"))
accepts("a 'rad' parameter — createByReal is already radians",
        _P + _ADD.format("swing", 1.57, "rad"))
accepts("a UNITLESS parameter, which is what createByReal is for",
        _P + _ADD.format("teeth", 24, ""))
accepts("the CORRECT form: val_mm does the converting",
        _P + "params.add('body_length', val_mm(60), 'mm', 'c')")
accepts("createByString, which states its own unit",
        _P + "params.add('body_length', "
        "adsk.core.ValueInput.createByString('60 mm'), 'mm', 'c')")
accepts("createByReal(mm(60)) — mm() has already converted",
        _P + "params.add('body_length', "
        "adsk.core.ValueInput.createByReal(mm(60)), 'mm', 'c')")
# LITERALS ONLY, the bargain `_literal_in_typed_slot` makes: a variable may
# legitimately already hold centimetres, and rejecting those blocks valid work.
accepts("a VARIABLE, which cannot be judged from the source",
        _P + "v = 6.0\n"
        "params.add('body_length', adsk.core.ValueInput.createByReal(v), "
        "'mm', 'c')")
accepts("a unit string this does not recognise — it could be mass or time",
        _P + _ADD.format("load", 5, "kg"))
accepts("a unit given by a VARIABLE, so nothing is declared in the source",
        _P + "u = 'mm'\n"
        "params.add('body_length', adsk.core.ValueInput.createByReal(60), "
        "u, 'c')")
# `add` is one of the commonest member names in this API. The check needs the
# whole conjunction — the right arity, a createByReal LITERAL in the value
# slot, and a recognised unit STRING right after it — so no ordinary `add`
# anywhere in either cheatsheet can trip it.
accepts("root.sketches.add(plane) — one argument, no unit anywhere",
        "sk = root.sketches.add(root.xYConstructionPlane)")
accepts("an extrude add, which takes no unit string",
        "sk = root.sketches.add(root.xYConstructionPlane)\n"
        "ext = root.features.extrudeFeatures\n"
        "inp = ext.createInput(profile_of(sk), "
        "adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "feat = ext.add(inp)")
accepts("a THIRD argument that is a string but not a unit",
        _P + "params.add('x', adsk.core.ValueInput.createByReal(60), "
        "'not a unit', 'c')")
# NO unit argument at all, so nothing is declared and nothing is provable. This
# is the case that holds the arity guard honest: without it the check reaches
# past the end of the argument list, and every other snippet here has either one
# argument (skipped) or four (in range), so the mutation was MISSED until a call
# with exactly two existed.
accepts("an add with no unit argument at all — nothing is declared",
        _P + "params.add('x', adsk.core.ValueInput.createByReal(60))")


# TWO INDEPENDENT STATEMENTS OF ONE FACT, the idiom test_knowledge_consistency
# uses for the family table. The sink list is hand-written, because the
# generated surface table is gitignored and so ABSENT on a fresh clone — a
# check keyed on it would be silent in the ordinary case, which is the whole
# reason `_DISTANCE_SINKS` is hand-written too. When a real table IS present it
# has to agree: a scan of every member for a signature carrying BOTH a
# ValueInput and a `units:` string returns exactly these two and nothing else.
# Read off the raw table rather than through Surface, because that scan is what
# established the fact in the first place.
if _REAL_SURFACE.exists():
    import json as _json_u
    import re as _re_u
    _detail = _json_u.loads(_REAL_SURFACE.read_text()).get("member_detail") or {}
    _pairs = sorted({
        k.rsplit(".", 1)[1] for k, v in _detail.items()
        if isinstance(v, str) and "ValueInput" in v
        and _re_u.search(r"\bunits\s*:", v)
    })
    check("the hand-written sink list matches what a real API table says",
          _pairs == sorted(llm._UNIT_DECLARING_VALUE_SLOTS),
          f"table says {_pairs}, code says "
          f"{sorted(llm._UNIT_DECLARING_VALUE_SLOTS)} "
          f"({len(_detail)} members scanned)")


section("the three new checks over known-good code: the false-positive rate")

# The standard this project sets for any new check, and the only reason a
# claim this broad is safe to make: a defective input comes back rejected AND
# every correct one comes back silent. The corpus is every catalog template
# (through the self-test groups, which render all of them with real slot
# values), every code block in both cheatsheets, and the shipped
# fresh-document script.
import agents.geometryAgent as _geo  # noqa: E402
import fusion_selftest as _selftest  # noqa: E402
import instructions as _single  # noqa: E402

_corpus = [(f"selftest:{g[0][:24]}", _selftest.catalog_script(g[2]))
           for g in _selftest.CATALOG_GROUPS]
for _name, _text in (("geometryAgent", _geo.INSTRUCTIONS),
                     ("instructions.py", _single.INSTRUCTIONS)):
    # The same longest-run-that-parses-and-calls-something extractor
    # test_cheatsheet uses, minus the lines each sheet marks WRONG — those are
    # deliberately broken and asserting they pass would invert the sheet.
    _lines = [ln for ln in _text.splitlines()
              if not ln.strip().lstrip("# ").upper().startswith("WRONG")]
    _i = 0
    while _i < len(_lines):
        _found = None
        # Bounded at 40 lines: no worked example in either sheet is longer,
        # and an unbounded scan is quadratic in the whole 1000-line prompt.
        for _j in range(min(len(_lines), _i + 40), _i, -1):
            _chunk = "\n".join(ln.strip() for ln in _lines[_i:_j])
            if not _chunk.strip():
                continue
            try:
                _tree = _ast.parse(_chunk)
            except SyntaxError:
                continue
            if _j - _i > 1 and any(isinstance(n, _ast.Call)
                                   for n in _ast.walk(_tree)):
                _found = (_j, _chunk)
                break
        if _found:
            _corpus.append((f"{_name}:{_i}", _found[1]))
            _i = _found[0]
        else:
            _i += 1
_corpus.append(("FRESH_DOCUMENT_SCRIPT", llm.FRESH_DOCUMENT_SCRIPT))

_NEW_CHECKS = (llm._raw_fillet_radius, llm._list_for_collection_add,
               llm._open_sketch_loop, llm._parameter_value_into_helper,
               llm._millimetres_into_raw_sink, llm._unit_declared_raw_value)
_false = []
for _label, _code in _corpus:
    _hits = [m for _c in _NEW_CHECKS for m in _c(_ast.parse(_code))]
    if _hits:
        _false.append((_label, _hits[0][:120]))
check("the corpus was actually assembled, not silently emptied",
      len(_corpus) >= 60,
      f"{len(_corpus)} scripts — under 60 means the extractor stopped finding "
      f"them and the sweep below asserts nothing")
check(f"none of {len(_corpus)} known-good scripts is rejected by the new checks",
      not _false, f"{_false[:4]}")


# Still conditional, but for a much smaller reason than it used to be. The
# `_literal_in_typed_slot` section no longer needs the GENERATED table — it
# runs on the synthetic one built above, on every machine — so only the two
# objection-width checks, which read a real member list, are keyed on it. The
# old split was 169/161, and the 161 branch is what let those eight checks
# vanish on every fresh clone without the floor noticing. Both numbers are
# exact: lower either one and a check that stopped running stops being seen.

section("an unbounded delete loop is the one defect that HANGS rather than fails")
# Every other objection in this file saves a Fusion round trip. This one is the
# only place the defect can be caught at all: once the loop is running there is
# no error and nothing to retry, only the 90 s timeout. 20260916_205543 step 42
# wrote four of them, Fusion sat at 170% CPU, and the run ended with all three
# bodies and 51 features still in place — no progress for the whole hang.

_HUNG = """\
root = design.rootComponent
occs = root.occurrences
while occs.count > 0:
    occs.item(0).deleteMe()
bodies = root.bRepBodies
while bodies.count > 0:
    bodies.item(0).deleteMe()
"""

_out = check_script(_HUNG)
check("the script that hung a run is refused", bool(_out) and "UNBOUNDED" in _out,
      str(_out)[:200])
check("  ...and it names the action to use instead",
      _out and "delete_bodies" in _out, str(_out)[:200])
check("  ...and the hand-written form that is safe",
      _out and "list(coll)" in _out, str(_out)[:200])

# ONE OBJECTION FOR ONE MISTAKE MADE FOUR TIMES. `_condense_error` truncates
# from the FRONT, so four copies of the paragraph would hand the builder the
# tail of the last one and none of the diagnosis — the defect this codebase
# already records for the unknown-action message.
check("one objection, not one per loop", _out.count("•") == 1,
      f"{_out.count(chr(8226))} bullets")
check("  ...and it fits the error preview budget", len(_out) <= llm.ERROR_PREVIEW_CHARS,
      f"{len(_out)} > {llm.ERROR_PREVIEW_CHARS}")
check("  ...while still naming every loop", "3" in _out and "6" in _out,
      _out)

# WHAT IT LEAVES ALONE, and each is a real shape rather than a hypothetical.
check("an index that walks DOWN is not this defect",
      not check_script("planes = root.constructionPlanes\n"
                       "i = planes.count - 1\n"
                       "while i >= 0:\n"
                       "    planes.item(i).deleteMe()\n"
                       "    i -= 1\n"),
      "that loop terminates whatever Fusion answers — it is the fifth loop in "
      "the same logged script and it is fine")
check("a loop that READS the Boolean is not this defect",
      not check_script("bodies = root.bRepBodies\n"
                       "while bodies.count > 0:\n"
                       "    if not bodies.item(0).deleteMe():\n"
                       "        raise ValueError('refused')\n"),
      "a script that already handles the refusal has no unbounded path")
check("a `for` over a snapshot is the advised form and passes",
      not check_script("for b in list(root.bRepBodies):\n    b.deleteMe()\n"))
# Defined names only: `consume(sk)` was written here first and the
# undefined-name scan fired, so the case passed on a DIFFERENT objection and
# said nothing about this one.
check("a while-count loop that does not delete is untouched",
      not check_script("while root.bRepBodies.count > 0:\n    break\n"))
check("a delete with no while at all is untouched",
      not check_script("root.bRepBodies.itemByName('Scrap').deleteMe()\n"))

# THE SCANNER WOULD SEE THE DEFECT IT EXISTS FOR — proved against the real
# thing rather than asserted, the rule this suite applies to every sweep.
check("the check is reached through check_script, not only defined",
      bool(check_script("c = root.bRepBodies\nwhile c.count > 0:\n"
                        "    c.item(0).deleteMe()\n")))
# A `break` IS A SECOND EXIT, so the loop is bounded whatever Fusion answers.
# Found as a live false positive on the ordinary "delete until" idiom, by
# re-reading the check rather than by any case that existed.
check("a loop with its own `break` is left alone",
      not check_script("bodies = root.bRepBodies\n"
                       "while bodies.count > 0:\n"
                       "    b = bodies.item(0)\n"
                       "    if b.name == 'Keep':\n"
                       "        break\n"
                       "    b.deleteMe()\n"),
      "`while ...: if keep: break; b.deleteMe()` terminates")
# ...but a `break` belonging to a NESTED loop does not exit this one, which is
# why the walk stops at a nested loop instead of using ast.walk.
check("  ...and a break in a NESTED loop does not excuse it",
      bool(check_script("bodies = root.bRepBodies\n"
                        "while bodies.count > 0:\n"
                        "    for f in bodies.item(0).faces:\n"
                        "        break\n"
                        "    bodies.item(0).deleteMe()\n")),
      "that break exits the for, and the while still spins")

raise SystemExit(report(
    min_checks=263 if fusion_api_surface.load() is not None else 260))
