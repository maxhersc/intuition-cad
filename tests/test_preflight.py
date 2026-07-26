"""llm.check_script — reject scripts that cannot run, before Fusion is involved.

The rejection cases are the actual wasted steps from a real build
(self_correction_logs/20260725_203429): a `_s` typo and two invented
`adsk.core` attributes cost four Fusion round-trips between them. The
acceptance cases are the scripts from that same run that DID work, so the
check can never start blocking valid builds.
"""

from _harness import check, report, section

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

section("other certain failures")
rejects("syntax error", "for e in body.edges\n    ec.add(e)",
        "SyntaxError", "NOT sent")
rejects("empty script", "   ", "empty")
rejects("misspelled helper", "prof = profile_off(sk)",
        "`profile_off`", "Did you mean `profile_of`?")
rejects("adsk.core.p3d", "pt = adsk.core.p3d(1, 2)", "bare helper")
rejects("undefined name in a loop body",
        "for e in body.edges:\n    ec.add(e)", "not defined")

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

section("a false positive must not be able to block a build forever")
# check_script is a heuristic; Fusion is the ground truth. If the agent keeps
# insisting on a script this rejects, it has to reach Fusion — otherwise one
# bad heuristic burns the entire step cap with the script never running.
import json  # noqa: E402

import pipeline  # noqa: E402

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
pipeline.run_builder("geometryAgent", ctx, "geometry", None, lambda *a, **k: None)

check("the insisted-on script eventually reached Fusion", bool(sent_to_fusion),
      f"{len(sent_to_fusion)} script(s) sent")
check(f"...after exactly {pipeline.PREFLIGHT_OVERRIDE_AFTER} rejections",
      len(sent_to_fusion) == pipeline.MAX_BUILDER_STEPS - pipeline.PREFLIGHT_OVERRIDE_AFTER,
      f"{pipeline.MAX_BUILDER_STEPS} steps, "
      f"{pipeline.MAX_BUILDER_STEPS - len(sent_to_fusion)} rejected first")

raise SystemExit(report(min_checks=22))
