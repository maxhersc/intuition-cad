"""The pipeline's own builder loop, building in the real kernel.

`test_kernel.py` proves the kernel. `test_backend.py` proves the switch with
a fake kernel. This is where the two meet: `AI_CAD_BACKEND=kernel`, the REAL
`pipeline.run_builder`, the REAL kernel process underneath, and only the
model's replies scripted (`call_vision_model`, the mock point every other
module uses).

So what is asserted here is what a live run depends on and nothing else
covers: that a catalog action rendered by `fusion_actions`, checked by
`llm.check_script`, sent through `llm.run_script_in_fusion` and executed by
the kernel leaves geometry that `design_checks.check_geometry` — the same
arithmetic the review stage uses — has no blocking objection to.

SKIPS when no kernel is installed.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"

import design_checks  # noqa: E402
import fusion_actions  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-pipeline-"))
# The review renders go where the sheet builder reads them. Pointed at a
# temporary folder so a test run never overwrites a real run's pictures.
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"

KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

PROMPTS: list[str] = []
LOGGED: list[tuple] = []


def drive(agent, phase, plan, decisions, *, max_steps=12, critique=None,
          materials_plan=None, fresh=True):
    """Run the real builder over scripted tool calls, in the real kernel."""
    PROMPTS.clear()
    LOGGED.clear()
    at = {"i": 0}

    def model(prompt, image_path=None, text_model=None):
        PROMPTS.append(prompt)
        i = min(at["i"], len(decisions) - 1)
        at["i"] += 1
        return json.dumps({"thought": "scripted", **decisions[i]})

    real = pipeline.call_vision_model
    pipeline.call_vision_model = model
    try:
        llm.ensure_fusion_ready()
        if fresh:
            llm.send_request_to_fusion("new_document")
        ctx = pipeline.PipelineContext(brief="a coffee mug with a handle")
        ctx.requirements = {"part": "Coffee mug", "process": "3d_print",
                            "dimensions_mm": {"height": 95}}
        ctx.plan = plan
        ctx.materials_plan = materials_plan
        ctx.refresh_state()
        outcome = pipeline.run_builder(agent, ctx, phase, critique,
                                       lambda *a: LOGGED.append(a),
                                       max_steps=max_steps)
        ctx.refresh_state()
    finally:
        pipeline.call_vision_model = real
    return outcome, ctx


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


# ═════════════════════════════════════════════════════════════════════════════
section("The harness's copies of what the kernel offers are the kernel's own")

llm.ensure_fusion_ready()
described = llm.send_request_to_fusion("describe")
check("the script names llm checks against are the names the kernel injects",
      set(described["globals"]) == set(llm.KERNEL_SCRIPT_GLOBALS),
      sorted(set(described["globals"]) ^ set(llm.KERNEL_SCRIPT_GLOBALS)))
extra = {"set_material", "material_of"}
check("the ported actions are exactly the operations the kernel has",
      set(described["ops"]) - extra == set(fusion_actions.KERNEL_PORTED),
      sorted((set(described["ops"]) - extra)
             ^ set(fusion_actions.KERNEL_PORTED)))
# A MACRO HAS NO OPERATION OF ITS OWN. `enclosure` is offered on the kernel
# because every piece it expands into is ported (`fusion_actions.kernel_has`),
# so it is in `available()` and has no signature to compare against; its pieces
# are each compared here in their own right.
operations = [a for a in fusion_actions.available()
              if a.id in fusion_actions.KERNEL_PORTED]
for action in operations:
    slots = {s.name: s.required for s in action.slots}
    params = {p["name"]: p["required"]
              for p in described["signatures"][action.id]}
    check(f"`{action.id}`: the action's slots are the operation's arguments",
          slots == params, (slots, params))
check("and that loop ran over every ported action",
      len(operations) == len(fusion_actions.KERNEL_PORTED) >= 12)

# ═════════════════════════════════════════════════════════════════════════════
section("A marked mug plan, built by the real builder loop in the real kernel")

MUG_PLAN = {
    "design_intent": {
        "archetype": "A coffee mug with a loop handle",
        "stance": "upright, Ø85 at the rim tapering to a Ø72 foot, 95 tall",
        "key_move": "one unbroken taper from rim to foot",
        "finishing": "R1 on the rim, a 1 mm chamfer under the foot",
        "signature": "a rim rolled to R1 so the lip drinks clean",
        "function": {"mode": "none", "holds": "none"},
        "envelope_mm": {"width": 129, "depth": 85, "height": 95},
    },
    "parameters": [{"name": "body_dia", "value_mm": 85},
                   {"name": "wall", "value_mm": 3.5}],
    "steps": [
        "1. [user_parameters] body_dia 85, foot_dia 72, height 95, wall 3.5",
        "2. [revolve_profile] Revolve Ø85 at the rim tapering to Ø72 at the "
        "foot, 95 tall -> solid 'Mug'",
        "3. [shell_body] Shell 'Mug', wall 3.5, open at the top; the cavity "
        "runs 91.5 deep",
        "4. [sweep_handle] Sweep a Ø11 handle from z=18 to z=85, 30 clear",
        "5. [fillet_edges] Fillet the rim R1",
        "6. [chamfer_edges] Chamfer the base 1 mm",
    ],
}
BUILD = [
    {"tool": "run_actions", "plan_step": 1, "actions": [
        {"action": "user_parameters",
         "args": {"names": ["body_dia", "foot_dia", "height", "wall"],
                  "values_mm": [85, 72, 95, 3.5]}},
        {"action": "revolve_profile",
         "args": {"body_name": "Mug", "rim_dia_mm": 85, "foot_dia_mm": 72,
                  "height_mm": 95}},
        {"action": "shell_body",
         "args": {"body_name": "Mug", "wall_mm": 3.5, "open_face": "top"}}]},
    {"tool": "run_action", "plan_step": 4, "action": "sweep_handle",
     "args": {"body_name": "Mug", "attach_dia_mm": 83.6, "wall_mm": 3.5,
              "top_z_mm": 85, "bottom_z_mm": 18, "clear_depth_mm": 30,
              "section_dia_mm": 11, "attach_dia_bottom_mm": 74.5}},
    {"tool": "run_actions", "plan_step": 5, "actions": [
        {"action": "fillet_edges",
         "args": {"body_name": "Mug", "radius_mm": 1, "where": "top"}},
        {"action": "chamfer_edges",
         "args": {"body_name": "Mug", "distance_mm": 1, "where": "bottom"}}]},
    {"tool": "done", "summary": "A shelled mug with a loop handle."},
]
outcome, ctx = drive("geometryAgent", "geometry", MUG_PLAN, BUILD)
mug = body(ctx.state, "Mug")
check("the build ended `done`", outcome.ended == "done", outcome.ended)
check("six operations ran in four model calls: batching works on the kernel",
      outcome.scripts_run == 6 and len(PROMPTS) == 4,
      (outcome.scripts_run, len(PROMPTS)))
check("none of them failed", outcome.failures == 0, outcome.failures)
check("there is one body, in one piece",
      len(ctx.state["bodies"]) == 1 and mug["disjoint_lumps"] == 1, ctx.state)
check("it is hollow and OPEN", mug["top_opening_mm2"] > 4000
      and mug["bbox_fill"] < 0.2, mug)
check("its handle is a loop", mug["through_holes"] == 1, mug)
check("it stands on a real base", mug["base_footprint_mm2"] > 3000, mug)
check("it is the size the plan declared: 95 tall",
      mug["bounding_box_mm"]["max"][2] == 95.0, mug["bounding_box_mm"])
kinds = [e["entity_type"] for e in ctx.state["timeline"]]
check("the log reads as the plan: revolve, shell, sweep, fillet, chamfer",
      kinds == ["RevolveFeature", "ShellFeature", "SweepFeature",
                "FilletFeature", "ChamferFeature"], kinds)
check("the fillet's radius is on record", ctx.state["fillet_radii_mm"] == [1.0])
findings = design_checks.check_geometry(MUG_PLAN, ctx.state)
blocking = [f for f in findings if getattr(f, "blocking", False)]
check("THE REVIEW'S OWN ARITHMETIC HAS NO BLOCKING OBJECTION TO IT",
      not blocking, [str(f) for f in blocking])
check("the state text the next prompt carries describes that mug",
      "Mug (solid)" in ctx.state_text and "top opening" in ctx.state_text
      and "at x -42.4..80.5" in ctx.state_text
      and "1 hole(s) through it" in ctx.state_text, ctx.state_text)
check("the builder was sent the kernel sheet, with this plan's slots",
      "Athena's CAD kernel" in PROMPTS[0] and "attach_dia_mm" in PROMPTS[0]
      and "adsk" not in PROMPTS[0], PROMPTS[0][:200])
check("all four review renders were written where the sheet reads them",
      llm.RENDER_PATH.exists()
      and all(p.exists() for p in llm.RENDER_VIEW_PATHS.values()),
      [str(p) for p in [llm.RENDER_PATH, *llm.RENDER_VIEW_PATHS.values()]
       if not p.exists()])
sheet = llm.review_image()
check("the review image the vision reviewer gets exists",
      sheet is not None and Path(sheet).exists(), sheet)

# ═════════════════════════════════════════════════════════════════════════════
section("A batch that fails is rolled back whole, by the kernel's own revert")

# ALL OR NOTHING (`run_builder._undo_batch`). The fillet succeeds, the shell
# cannot, and the design must end as the mug stood BEFORE the batch: the
# fillet undone by a real revert, not merely never shown.
outcome, ctx = drive("geometryAgent", "geometry", MUG_PLAN, [
    {"tool": "run_action", "action": "revolve_profile",
     "args": {"body_name": "Mug", "rim_dia_mm": 85, "foot_dia_mm": 72,
              "height_mm": 95}},
    {"tool": "run_actions", "actions": [
        {"action": "fillet_edges",
         "args": {"body_name": "Mug", "radius_mm": 1, "where": "top"}},
        {"action": "shell_body",
         "args": {"body_name": "Mug", "wall_mm": 60, "open_face": "top"}},
        {"action": "chamfer_edges",
         "args": {"body_name": "Mug", "distance_mm": 1}}]},
    {"tool": "done", "summary": "stopped"}])
mug = body(ctx.state, "Mug")
check("the body from before the batch is there", mug is not None,
      ctx.state["bodies"])
check("the impossible shell changed nothing: the mug is still solid",
      mug is not None and mug["volume_cm3"] == 460.8337
      and mug["top_opening_mm2"] == 0.0, mug)
check("the fillet that ran before it was rolled back: only the revolve is left",
      [e["entity_type"] for e in ctx.state["timeline"]] == ["RevolveFeature"],
      ctx.state["timeline"])
check("three scripts were sent, the fillet undone and the shell failed",
      outcome.scripts_run == 3 and outcome.failures == 1,
      (outcome.scripts_run, outcome.failures))
check("the builder is told WHY, in the kernel's own words",
      "leaves no cavity" in PROMPTS[2], PROMPTS[2][-1500:])
check("  ...and that the batch was rolled back with it",
      "Resend the WHOLE batch" in PROMPTS[2], PROMPTS[2][-1500:])

# ═════════════════════════════════════════════════════════════════════════════
section("A hand-written script goes through preflight and the kernel")

PEG = ("post = Part.makeCylinder(4, 20, V(0, 0, 8))\n"
       "plate = body('Plate')\n"
       "joined = one_solid(plate.fuse(post))\n"
       "if len(joined.Solids) != 1:\n"
       "    raise ValueError('the post did not fuse')\n"
       "set_body('Plate', joined)\n"
       "print('height', round(bbox(joined).ZLength, 1))")
# TWO BUILDERS, because no shipped agent writes scripts any more: the
# geometry builder is actions-only and refuses `run_script` at the parser, so
# the plate is an action and the scripts go through the test-only
# `scriptBuilderAgent` that exists to drive this path (see `_script_builder`).
PEG_PLAN = {"design_intent": {}, "parameters": [],
            "steps": ["1. a 40 x 40 x 10 plate", "2. a Ø8 post on it"]}
drive("geometryAgent", "geometry", PEG_PLAN, [
    {"tool": "run_action", "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 40, "width_mm": 40,
              "height_mm": 10}},
    {"tool": "done", "summary": "a plate"}])
outcome, ctx = drive("scriptBuilderAgent", "geometry", PEG_PLAN, [
    {"tool": "run_script", "script": "sk = root.sketches.add(root.xYConstructionPlane)"},
    {"tool": "run_script", "script": PEG},
    {"tool": "done", "summary": "a plate with a post"}], fresh=False)
plate = body(ctx.state, "Plate")
check("a Fusion script is stopped by preflight and never reaches the kernel",
      any("`root` is Fusion's" in p for p in PROMPTS), PROMPTS[-1][-800:])
check("the kernel script ran: the plate is now 28 tall with its post",
      plate["bounding_box_mm"]["max"][2] == 28.0, plate["bounding_box_mm"])
check("a script's own change is on the log as what it did",
      "JoinFeature" in ctx.state["timeline"][-1]["entity_type"],
      ctx.state["timeline"])
check("the build ended `done`: two steps on the log, one script refused",
      outcome.ended == "done" and len(ctx.state["timeline"]) == 2
      and outcome.failures == 1,
      (outcome.ended, len(ctx.state["timeline"]), outcome.failures))

# ═════════════════════════════════════════════════════════════════════════════
section("Materials: one call, and the build is not read as a stall")

outcome, ctx = drive("scriptBuilderAgent", "materials", MUG_PLAN, [
    {"tool": "run_script", "script": "ops.set_material(material='PETG')"},
    {"tool": "done", "summary": "PETG applied."}],
    materials_plan={"material": "PETG", "reason": "food safe"}, fresh=False)
plate = body(ctx.state, "Plate")
check("the body carries its material", plate["material"] == "PETG", plate)
check("and its mass at that material's density",
      abs(plate["mass_g"] - plate["volume_cm3"] * 1.27) < 0.01, plate)
check("the state text shows it", "material PETG" in ctx.state_text,
      ctx.state_text)
check("the materials build ended `done`, not `stalled`",
      outcome.ended == "done", outcome.ended)
check("applying a material is a step on the log",
      ctx.state["timeline"][-1]["entity_type"] == "MaterialFeature")
check("the materials builder was sent the kernel sheet",
      "ops.set_material" in PROMPTS[0] and "materialLibraries" not in PROMPTS[0])
outcome, ctx = drive("scriptBuilderAgent", "materials", MUG_PLAN, [
    {"tool": "run_script", "script": "ops.set_material(material='Unobtainium')"},
    {"tool": "done", "summary": "could not apply it"}], fresh=False)
check("a material the kernel does not know is refused with the ones it does",
      "no material matches 'Unobtainium'" in PROMPTS[1]
      and "stainless" in PROMPTS[1], PROMPTS[1][-600:])

import agents  # noqa: E402

known = llm.run_script_in_fusion(
    "for name in " + repr(list(
        agents.AGENTS["materialsPlanningAgent"].KERNEL_MATERIALS))
    + ":\n    print(name, '->', (ops.material_of(name) or ['UNKNOWN'])[0])")
check("every material the planner is told it may pick is one the kernel has",
      known["status"] == "success" and "UNKNOWN" not in known["stdout"]
      and len(known["stdout"].splitlines()) >= 20, known["stdout"])
check("the longest matching name wins: stainless steel is not plain steel",
      "stainless steel -> stainless" in known["stdout"], known["stdout"])

# ═════════════════════════════════════════════════════════════════════════════
section("A new run starts in a new design")

ctx = pipeline.PipelineContext(brief="another part")
ctx.refresh_state()
check("the design still holds the last run's plate",
      [b["name"] for b in ctx.state["bodies"]] == ["Plate"])
note = pipeline.start_in_clean_document(ctx)
check("the next run is moved to a new design and told so",
      "Started a new design" in note and "1 body" in note, note)
check("which is empty", ctx.state["bodies"] == [] and ctx.state["timeline"] == []
      and ctx.state["parameters"] == [], ctx.state)

answer = llm.api_lookup("ops.sweep_handle")
check("an API lookup is answered from the live kernel, with the real arguments",
      "attach_dia_mm" in answer and "clear_depth_mm" in answer, answer)
answer = llm.api_lookup("Shape.makeFillet")
check("and it knows the kernel's own solids", "makeFillet" in answer, answer)
answer = llm.api_lookup("ops.shel_body")
check("a misspelt name is answered with the nearest real one",
      "shell_body" in answer, answer)

# ═════════════════════════════════════════════════════════════════════════════
section("'Make it 20 mm taller' REPLAYS the build, with no model call")
# THE FAST PATH THAT MOVES THE PART. Every catalog action renders its sizes as
# numbers, so setting a parameter used to change the table and nothing else;
# on the kernel the fast path refused outright. Now the build is kept as a
# recipe and replayed from the first step that reads the parameter.
import session as design_session  # noqa: E402

BOX_PLAN = {"design_intent": {"archetype": "Open box"},
            "parameters": [{"name": "box_length", "value_mm": 40},
                           {"name": "box_width", "value_mm": 30},
                           {"name": "box_height", "value_mm": 20,
                            "description": "overall height"},
                           # Not a height word, or "taller" is ambiguous and
                           # the fast path rightly refuses it.
                           {"name": "floor_clearance", "value_mm": 18,
                            "description": "box_height less the floor"}],
            "steps": ["1. [user_parameters] the parameters",
                      "2. [extrude_rectangle] 'Box' box_length x box_width x "
                      "box_height",
                      "3. [shell_body] 'Box' wall 2, open top"]}
outcome, ctx = drive("geometryAgent", "geometry", BOX_PLAN, [
    {"tool": "run_actions", "actions": [
        {"action": "user_parameters",
         "args": {"names": "box_length,box_width,box_height,floor_clearance",
                  "values_mm": "40,30,20,18"}},
        {"action": "extrude_rectangle",
         "args": {"body_name": "Box", "length_mm": "box_length",
                  "width_mm": "box_width", "height_mm": "box_height"}},
        {"action": "shell_body",
         "args": {"body_name": "Box", "wall_mm": 2, "open_face": "top"}}]},
    {"tool": "done", "summary": "a box"}])
check("the box was built, and its recipe kept",
      outcome.ended == "done"
      and [e["action"] for e in ctx.recipe]
      == ["user_parameters", "extrude_rectangle", "shell_body"], ctx.recipe)
check("  ...with the sizes as the builder wrote them, names and all",
      ctx.recipe and ctx.recipe[1]["args"]["height_mm"] == "box_height",
      ctx.recipe[1:2])
sess = design_session.DesignSession(id="replay", plan=BOX_PLAN,
                                    requirements={"part": "box"})
pipeline._absorb(sess, ctx, "completed")
built = body(ctx.state, "Box")


def _no_model(*_a, **_k):
    raise AssertionError("the fast path called a model")


real_model = pipeline.call_vision_model
pipeline.call_vision_model = _no_model
try:
    answer = pipeline.try_parametric_edit("make it 20 mm taller",
                                          sess.requirements, session=sess)
finally:
    pipeline.call_vision_model = real_model
state = llm.get_fusion_state()["state"]
box = body(state, "Box")
check("it answered as a replay, not a fall-through to the full pipeline",
      answer and "rebuilt the 2 step(s)" in answer, answer)
check("the box is 20 mm taller", box["bounding_box_mm"]["max"][2] == 40.0,
      box["bounding_box_mm"])
check("  ...and still shelled open: the shell step ran again on the new block",
      box["top_opening_mm2"] > 0 and box["volume_cm3"] > built["volume_cm3"],
      (box, built))
check("  ...with nothing dead left on the log: one extrude, one shell",
      [e["entity_type"] for e in state["timeline"]]
      == ["ExtrudeFeature", "ShellFeature"], state["timeline"])
check("the parameter holds the new value",
      next(p["value_mm"] for p in state["parameters"]
           if p["name"] == "box_height") == 40.0, state["parameters"])
check("the session's recipe is the replayed build, still in names",
      sess.recipe[1]["args"]["height_mm"] == "box_height"
      and len(sess.recipe) == 3, sess.recipe)
check("  ...and its snapshot is the new document, so the next edit matches",
      design_session.compare(sess.snapshot, state).kind
      in (design_session.MATCH, design_session.EDITED))
check("the parameter derived from it BY HAND is named, not silently stale",
      answer and "floor_clearance" in answer, answer)

pipeline.call_vision_model = _no_model
try:
    answer = pipeline.try_parametric_edit("set box_height to 1",
                                          sess.requirements, session=sess)
finally:
    pipeline.call_vision_model = real_model
state = llm.get_fusion_state()["state"]
box = body(state, "Box")
check("an edit the build cannot take is undone by replaying the old value",
      answer and "Could not set box_height" in answer
      and "unchanged" in answer, answer)
check("  ...and the box is exactly as it was before the attempt",
      box["bounding_box_mm"]["max"][2] == 40.0 and box["top_opening_mm2"] > 0
      and next(p["value_mm"] for p in state["parameters"]
               if p["name"] == "box_height") == 40.0, (box, state["parameters"]))

# ═════════════════════════════════════════════════════════════════════════════
section("A known board's laid-out steps are built by the harness, not skipped")
# 20261012_030029's builder read the Pi 5's eight post and pilot steps as the
# box's own screw bosses and never built them. Here the scripted builder builds
# ONLY the box and calls done: the harness must build every laid-out step.
import re  # noqa: E402
import plan_repair  # noqa: E402
_pi, _ = plan_repair.repair({
    "design_intent": {"archetype": "A Raspberry Pi 5 case",
                      "function": {"mode": "encloses", "holds": "a Raspberry Pi 5",
                                   "access": "+Z", "article_mm": [85, 56, 1.6]}},
    "parameters": [],
    "steps": ["1. [enclosure] Build base and lid: length_mm=91, width_mm=62, "
              "height_mm=22, wall=2, lid=2, closure screws."]})
_dims = {k: float(re.search(rf"{k}_mm=(\d+(?:\.\d+)?)", _pi["steps"][0]).group(1))
         for k in ("length", "width", "height")}
_out, _ctx = drive("geometryAgent", "body", _pi, [
    {"tool": "run_action", "action": "enclosure", "plan_step": 1,
     "args": {"length_mm": _dims["length"], "width_mm": _dims["width"],
              "height_mm": _dims["height"], "closure": "screws"}},
    {"tool": "done", "summary": "the box is built"}])
_laid = [a["plan_step"] for a in _pi["harness_actions"]]
check("the harness built every laid-out step under its own plan step",
      _laid == list(range(2, 2 + 15)) and _out.scripts_run == 16
      and _out.failures == 0 and not _out.unlabelled and _out.ended == "done",
      (_out.scripts_run, _out.failures, _out.unlabelled, _out.ended))
_probe_script = (
    "from FreeCAD import Vector as V\n"
    "b, l = body('Base'), body('Lid')\n"
    "op = lambda s, x, y, z: not s.isInside(V(x, y, z), 0.01, True)\n"
    "bx, by = -42.5, -28.0\n"
    "posts = all(not op(b, bx+hx+2, by+hy, 4.7) and op(b, bx+hx, by+hy, 4.5)"
    " for hx, hy in ((3.5,3.5),(61.5,3.5),(3.5,52.5),(61.5,52.5)))\n"
    "xw, yw = b.BoundBox.XMax - 1, b.BoundBox.YMin + 1\n"
    "side = all(op(b, xw, by+a, 6.6+u/2) for a, u in ((10.2,13.5),(29.1,16),(47,16)))\n"
    "front = all(op(b, bx+a, yw, 6.6+u/2) for a, u in ((11.2,3.3),(25.8,3.5),(39.2,3.5)))\n"
    "lz = (l.BoundBox.ZMin + l.BoundBox.ZMax)/2\n"
    "header = all(op(l, bx+32.5+d, by+52.5, lz) for d in (-25,0,25))\n"
    "print('LAID', posts, side, front, header)\n")
_probe = KERNEL.request("execute_script", script=_probe_script, timeout=120)
check("  ...and the case holds the board on posts, every port open, the header clear",
      "LAID True True True True" in (_probe.get("stdout") or ""),
      _probe.get("stdout") or _probe.get("error"))

# 20261012_124230: a critique's rebuild rewound a verified Pi 4 case to before
# its first port opening; nothing rebuilt the laid-out steps, and the case it
# finished with had no ports. A rewind now hands them back to the harness.
_first_port = min(a["plan_step"] for a in _pi["harness_actions"]
                  if a["action"] == "face_pocket")
_rebuild = [{"tool": "rewind", "plan_step": _first_port},
            {"tool": "done", "summary": "rebuilt"}]
_at = {"i": 0}


def _scripted(prompt, image_path=None, text_model=None):
    i = min(_at["i"], len(_rebuild) - 1)
    _at["i"] += 1
    return json.dumps({"thought": "scripted", **_rebuild[i]})


_real_model = pipeline.call_vision_model
pipeline.call_vision_model = _scripted
try:
    _out3 = pipeline.run_builder("geometryAgent", _ctx, "body", ["fix the ports"],
                                 lambda *a: None, max_steps=12)
finally:
    pipeline.call_vision_model = _real_model
_probe3 = KERNEL.request("execute_script", script=_probe_script, timeout=120)
check("a rebuild that rewinds past the laid-out ports gets them all back",
      "LAID True True True True" in (_probe3.get("stdout") or "")
      and _out3.failures == 0,
      (_probe3.get("stdout") or _probe3.get("error"), _out3.failures))
# 20261012_120658: the builder named the box's bodies from the step's prose,
# 'BaseBody' and 'LidBody', and all 16 laid-out steps failed on 'Base'.
_pi2, _ = plan_repair.repair({
    "design_intent": {"archetype": "A Raspberry Pi 5 case",
                      "function": {"mode": "encloses", "holds": "a Raspberry Pi 5",
                                   "access": "+Z", "article_mm": [85, 56, 1.6]}},
    "parameters": [],
    "steps": ["1. [enclosure] Build base and lid: length_mm=91, width_mm=62, "
              "height_mm=22, wall=2, lid=2, closure screws."]})
_out2, _ = drive("geometryAgent", "body", _pi2, [
    {"tool": "run_action", "action": "enclosure", "plan_step": 1,
     "args": {"length_mm": _dims["length"], "width_mm": _dims["width"],
              "height_mm": _dims["height"], "closure": "screws",
              "base_body": "BaseBody", "lid_body": "LidBody"}},
    {"tool": "done", "summary": "the box is built"}])
check("  ...onto the box's own bodies when the builder named them otherwise",
      _out2.scripts_run == 16 and _out2.failures == 0 and _out2.ended == "done",
      (_out2.scripts_run, _out2.failures, _out2.ended))

# ═════════════════════════════════════════════════════════════════════════════
section("A phone case's openings are cut by the harness at the spec's places")
# 20261013_154755: an iPhone 16 case whose openings the builder placed by
# converting the spec's frame itself, three times over, and never got the
# volume buttons onto the part. Here the plan's opening steps are handed to
# the harness, the scripted builder sends one batch — the shell, then its OWN
# (wrong) USB-C pocket, then a microphone hole the harness was not given —
# and the harness cuts every spec opening in its place in that batch,
# against the case as the kernel built it (centred on z, not standing on 0).
_phone_spec = {
    "dimensions_mm": {"length": 75.6, "width": 151.6, "thickness": 12.0},
    "article": {"what": "iPhone 16", "size_mm": [71.6, 147.6, 7.8]},
    "features": [
        {"type": "opening", "for": "iPhone 16 screen", "face": "+Z",
         "along_mm": 0, "across_mm": 0, "width_mm": 68, "height_mm": 144},
        {"type": "opening", "for": "USB-C", "face": "-Y", "along_mm": 0,
         "z_mm": 6, "width_mm": 12.5, "height_mm": 6},
        {"type": "opening", "for": "speaker", "face": "-Y", "along_mm": -20,
         "z_mm": 6, "width_mm": 14, "height_mm": 3},
        {"type": "opening", "for": "volume up", "face": "-X", "along_mm": 30,
         "z_mm": 6, "width_mm": 10, "height_mm": 3},
        {"type": "opening", "for": "camera", "face": "-Z", "along_mm": -20,
         "across_mm": 55, "width_mm": 14, "height_mm": 26}]}
_phone, _phone_notes = plan_repair.repair({
    "design_intent": {"envelope_mm": {"width": 75.6, "depth": 151.6, "height": 12},
                      "function": {"mode": "encloses", "access": "+Z",
                                   "holds": "iPhone 16"}},
    "parameters": [{"name": "wall_thickness", "value_mm": 1.8}],
    "steps": [
        "1. [extrude_rectangle] Outer block \u2192 solid 'Outer'.",
        "2. [extrude_rectangle] Inner block \u2192 solid 'Inner'.",
        "3. [combine] Cut 'Inner' from 'Outer' \u2192 solid 'Case'.",
        "4. [face_pocket] Cut screen opening on face +Z, depth wall_thickness, "
        "through \u2192 modifies 'Case'.",
        "5. [face_pocket] Cut USB-C opening on face -Y, depth wall_thickness.",
        "6. [face_pocket] Cut speaker opening on face -Y, depth wall_thickness.",
        "7. [face_pocket] Cut volume-up opening on face -X, depth wall_thickness.",
        "8. [face_pocket] Cut rear camera opening on face -Z, depth wall_thickness.",
        "9. [face_pocket] Cut a microphone hole on face -Y at (-30, -75.8, 0), "
        "2 x 2, depth 1.8, through."]}, _phone_spec)
check("the plan's five spec openings are the harness's",
      [a["plan_step"] for a in _phone["harness_actions"]] == [4, 5, 6, 7, 8],
      (_phone.get("harness_actions"), _phone_notes))
_fp = lambda step, x, y, w, h: {  # noqa: E731
    "action": "face_pocket", "plan_step": step,
    "args": {"body_name": "Case", "face": "front", "center_x_mm": x,
             "center_y_mm": y, "center_z_mm": 0, "length_mm": w,
             "width_mm": h, "depth_mm": 1.8, "through": "yes"}}
_pout, _ = drive("geometryAgent", "body", _phone, [
    {"tool": "run_actions", "actions": [
        {"action": "extrude_rectangle", "plan_step": 1,
         "args": {"body_name": "Outer", "length_mm": 75.6, "width_mm": 151.6,
                  "height_mm": 12, "base_z_mm": -6}},
        {"action": "extrude_rectangle", "plan_step": 2,
         "args": {"body_name": "Inner", "length_mm": 72, "width_mm": 148,
                  "height_mm": 8.4, "base_z_mm": -4.2}},
        {"action": "combine", "plan_step": 3,
         "args": {"target_body": "Outer", "tool_body": "Inner",
                  "operation": "cut", "result_name": "Case"}},
        # The builder's OWN USB-C pocket, 30 mm along the wall from where
        # the spec puts it (a y off the face would only be projected back
        # onto it), and filed under the WRONG step — the combine's, as
        # 20261013_191526's builder filed its screen window under the lip's.
        # Its face and size are the USB-C's, so the harness's is cut instead.
        _fp(3, 30, -75.8, 12.5, 6),
        _fp(9, -30, -75.8, 2, 2)]},
    {"tool": "done", "summary": "the case is built"}])
check("  ...all cut, in the builder's one batch, with nothing failing",
      _pout.failures == 0 and _pout.ended == "done" and not _pout.unlabelled,
      (_pout.failures, _pout.ended, _pout.scripts_run))
check("  ...and the builder's own call for a harness step was not run",
      _pout.scripts_run == 9, _pout.scripts_run)
_phone_probe = KERNEL.request("execute_script", script=(
    "from FreeCAD import Vector as V\n"
    "c = body('Case')\n"
    "op = lambda x, y, z: not c.isInside(V(x, y, z), 0.01, True)\n"
    "print('OPEN', op(0, 0, 5.1), op(0, -74.9, 0), op(-20, -74.9, 0),"
    " op(-36.9, 30, 0), op(-20, 55, -5.1), op(-30, -74.9, 0))\n"
    "print('SHUT', op(30, -74.9, 0), op(-36.9, -30, 0), op(20, -55, -5.1),"
    " op(0, 74.9, 0))\n"), timeout=120)
_said = _phone_probe.get("stdout") or _phone_probe.get("error") or ""
check("  ...each opening open exactly where the spec put it on the case",
      "OPEN True True True True True True" in _said, _said)
check("  ...and the walls whole everywhere else",
      "SHUT False False False False" in _said, _said)

# ═════════════════════════════════════════════════════════════════════════════
section("An amendment builds only the change, onto the part as built")
# CHANGES.md. 20261012_231545 asked a finished Pi 5 case for lid
# counterbores and rebuilt the whole case in a new document. Here a plate is
# built, then changed four ways, each in the SAME document: a feature added
# at the end, one added before the finishing pass, one removed, and one that
# cannot be built and must leave the part exactly as it was.
import plan_diff  # noqa: E402

PLATE = {"design_intent": {"archetype": "A lid plate"},
         "parameters": [{"name": "plate_t", "value_mm": 4, "description": ""}],
         "steps": ["1. [user_parameters] plate_t.",
                   "2. [extrude_rectangle] 'Lid' 60 x 40 x plate_t.",
                   "3. [hole] 'Lid' at (20, 10), Ø3.4.",
                   "4. [chamfer_edges] 'Lid' 0.5 on the top edges."]}
_built, _bctx = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": "user_parameters", "plan_step": 1,
         "args": {"names": "plate_t", "values_mm": "4"}},
        {"action": "extrude_rectangle", "plan_step": 2,
         "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40,
                  "height_mm": "plate_t"}},
        {"action": "hole", "plan_step": 3,
         "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                  "dia_mm": 3.4}},
        {"action": "chamfer_edges", "plan_step": 4,
         "args": {"body_name": "Lid", "distance_mm": 0.5, "where": "top"}}]},
    {"tool": "done", "summary": "the plate"}])
check("the plate is built, and every recipe entry knows its plan step",
      _built.ended == "done" and [e["plan_step"] for e in _bctx.recipe] == [1, 2, 3, 4],
      ([e.get("plan_step") for e in _bctx.recipe], _built.final_error))
BASE_RECIPE = [dict(e) for e in _bctx.recipe]
BASE_STATE = _bctx.state


def amend_build(edits, decisions, recipe=None, plan=None):
    """Apply *edits* to the plate and build them with the model scripted."""
    plan = json.loads(json.dumps(plan or PLATE))
    amended = plan_diff.apply(plan, edits)
    PROMPTS.clear()
    at = {"i": 0}

    def model(prompt, image_path=None, text_model=None):
        PROMPTS.append(prompt)
        i = min(at["i"], len(decisions) - 1)
        at["i"] += 1
        return json.dumps({"thought": "scripted", **decisions[i]})

    ctx = pipeline.PipelineContext(brief="a lid plate")
    ctx.requirements = {"part": "lid plate"}
    ctx.plan = amended.plan
    real = pipeline.call_vision_model
    pipeline.call_vision_model = model
    try:
        ok, why = pipeline.build_amendment(ctx, plan, recipe or BASE_RECIPE,
                                           amended, lambda *a: None,
                                           context=["the change"])
    finally:
        pipeline.call_vision_model = real
    return ok, why, ctx, amended


def lid(ctx):
    return body(ctx.state, "Lid")


# 1. A feature at the end: no rewind at all, one builder call.
_tl0 = llm.timeline_len(BASE_STATE)
ok, why, actx, _a = amend_build(
    [{"op": "insert", "after": 4, "step": "[counterbore] 'Lid' M3 head at (20, 10)"}],
    [{"tool": "run_action", "action": "counterbore", "plan_step": 5,
      "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
               "clearance_dia_mm": 3.4, "head_dia_mm": 6, "head_depth_mm": 2}}])
check("a counterbore added at the end is built onto the part with one model call",
      ok and len(PROMPTS) == 1 and lid(actx)["through_holes"] == 1
      and lid(actx)["volume_cm3"] < body(BASE_STATE, "Lid")["volume_cm3"], (why, len(PROMPTS)))
check("  ...nothing before it was rebuilt: the timeline only grew by the new step",
      llm.timeline_len(actx.state) == _tl0 + 1, (llm.timeline_len(actx.state), _tl0))
check("  ...the builder was told it is building a change, and only step 5",
      "THIS BUILD IS A CHANGE TO A PART THAT IS ALREADY BUILT" in PROMPTS[0]
      and "Build ONLY plan step 5" in PROMPTS[0] and "[=] 4." in PROMPTS[0],
      PROMPTS[0][-2500:] if PROMPTS else "")
check("  ...and the recipe is the old one plus the new step",
      [e["plan_step"] for e in actx.recipe] == [1, 2, 3, 4, 5]
      and actx.recipe[-1]["action"] == "counterbore")

# Back to the plate as built, for the next change.
_drive_back = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": e["action"], "plan_step": e["plan_step"], "args": e["args"]}
        for e in BASE_RECIPE]},
    {"tool": "done", "summary": "the plate"}])
BASE_RECIPE = [dict(e) for e in _drive_back[1].recipe]
BASE_STATE = _drive_back[1].state

# 2. A feature before the finishing pass: rewind to it, build it, and the
#    harness replays the chamfer after it with no model call.
ok, why, actx, _a = amend_build(
    [{"op": "insert", "after": 3, "step": "[hole] 'Lid' a vent at (-20, -10), Ø3"}],
    [{"tool": "run_action", "action": "hole", "plan_step": 4,
      "args": {"body_name": "Lid", "center_x_mm": -20, "center_y_mm": -10,
               "dia_mm": 3}}])
check("a hole added before the finishing pass is built, and the chamfer replayed",
      ok and len(PROMPTS) == 1 and lid(actx)["through_holes"] == 2
      and [e["entity_type"] for e in actx.state["timeline"]].count("ChamferFeature") == 1,
      (why, len(PROMPTS), actx.state.get("timeline")))
check("  ...the replayed chamfer is recorded under its new step number",
      [(e["action"], e["plan_step"]) for e in actx.recipe][-2:]
      == [("hole", 4), ("chamfer_edges", 5)], [(e["action"], e["plan_step"]) for e in actx.recipe])

_drive_back = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": e["action"], "plan_step": e["plan_step"], "args": e["args"]}
        for e in BASE_RECIPE]},
    {"tool": "done", "summary": "the plate"}])
BASE_RECIPE = [dict(e) for e in _drive_back[1].recipe]
BASE_STATE = _drive_back[1].state

# 3. A removal: no model call at all.
ok, why, actx, _a = amend_build([{"op": "remove", "step": 3}],
                                [{"tool": "done", "summary": "unreachable"}])
check("removing the hole needs no model call, and the plate has no hole after",
      ok and PROMPTS == [] and lid(actx)["through_holes"] == 0
      and [e["action"] for e in actx.recipe] == ["user_parameters",
                                                 "extrude_rectangle", "chamfer_edges"],
      (why, len(PROMPTS), [e["action"] for e in actx.recipe]))

_drive_back = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": e["action"], "plan_step": e["plan_step"], "args": e["args"]}
        for e in BASE_RECIPE]},
    {"tool": "done", "summary": "the plate"}])
BASE_RECIPE = [dict(e) for e in _drive_back[1].recipe]
BASE_STATE = _drive_back[1].state

# 4. A change that cannot be built: a hole off the plate, every time. The
#    build stalls, and the part is put back exactly as it was.
_bad = {"tool": "run_action", "action": "hole", "plan_step": 4,
        "args": {"body_name": "Lid", "center_x_mm": 200, "center_y_mm": 0,
                 "dia_mm": 3}}
ok, why, actx, _a = amend_build(
    [{"op": "insert", "after": 3, "step": "[hole] 'Lid' at (200, 0)"}], [_bad])
check("a change that cannot be built is reported, not left half done",
      not ok and "step 4 could not be built" in why and "back as it was" in why, why)
check("  ...the plate is exactly as it was: same volume, same holes, same log",
      lid(actx)["volume_cm3"] == body(BASE_STATE, "Lid")["volume_cm3"]
      and lid(actx)["through_holes"] == 1
      and [e["entity_type"] for e in actx.state["timeline"]]
      == [e["entity_type"] for e in BASE_STATE["timeline"]],
      (lid(actx), actx.state.get("timeline")))
check("  ...and the plan and the recipe are the old ones",
      actx.plan["steps"] == PLATE["steps"]
      and [e["action"] for e in actx.recipe] == [e["action"] for e in BASE_RECIPE])

_drive_back = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": e["action"], "plan_step": e["plan_step"], "args": e["args"]}
        for e in BASE_RECIPE]},
    {"tool": "done", "summary": "the plate"}])
BASE_RECIPE = [dict(e) for e in _drive_back[1].recipe]
BASE_STATE = _drive_back[1].state

# 5. A kept step the change breaks: the plate made 0.4 mm thin, under which
#    the kept 0.5 mm chamfer cannot be cut. It goes to the builder with the
#    error, and the hole between them is still replayed.
ok, why, actx, _a = amend_build(
    [{"op": "replace", "step": 2, "with": "[extrude_rectangle] 'Lid' 60 x 40 x 0.4."}],
    [{"tool": "run_action", "action": "extrude_rectangle", "plan_step": 2,
      "args": {"body_name": "Lid", "length_mm": 60, "width_mm": 40, "height_mm": 0.4}},
     {"tool": "run_action", "action": "chamfer_edges", "plan_step": 4,
      "args": {"body_name": "Lid", "distance_mm": 0.1, "where": "top"}}])
check("a kept step the change broke is rebuilt by the builder, told why",
      ok and len(PROMPTS) == 2
      and "step 4 as it was built no longer fits after the change" in PROMPTS[1]
      and "Build ONLY plan step 4" in PROMPTS[1], (why, len(PROMPTS)))
check("  ...and the hole between them was replayed, not rebuilt",
      lid(actx)["through_holes"] == 1
      and [(e["action"], e["plan_step"]) for e in actx.recipe]
      == [("user_parameters", 1), ("extrude_rectangle", 2), ("hole", 3),
          ("chamfer_edges", 4)], [(e["action"], e["plan_step"]) for e in actx.recipe])

# ═════════════════════════════════════════════════════════════════════════════
section("A change through the lead's entry, then undone, with no new document")
# The whole of `run_from(sess, "amend")`: the planner's edits, the review of
# the change, the build of it and one look at the result — the model scripted
# by what each prompt is, everything else real. Then `undo`, with no model.
import dataclasses  # noqa: E402

import ledger  # noqa: E402
import session as design_session  # noqa: E402

_o, _c = drive("geometryAgent", "geometry", json.loads(json.dumps(PLATE)), [
    {"tool": "run_actions", "actions": [
        {"action": e["action"], "plan_step": e["plan_step"], "args": e["args"]}
        for e in BASE_RECIPE]},
    {"tool": "done", "summary": "the plate"}])
sess = design_session.DesignSession(
    id="kernel-amend", brief="a lid plate", requirements={"part": "lid plate"},
    plan=json.loads(json.dumps(PLATE)), recipe=[dict(e) for e in _c.recipe],
    build_outcome=dataclasses.asdict(_o), ended="completed",
    sync=design_session.MATCH, snapshot=design_session.snapshot(_c.state))
_before = body(_c.state, "Lid")
_tl_before = llm.timeline_len(_c.state)
SAID = []
EDITS = [{"op": "insert", "after": 4,
          "step": "[counterbore] 'Lid' an M3 head recess on the hole at (20, 10)"}]


def by_prompt(prompt, image_path=None, text_model=None):
    if "THE CURRENT PLAN — ALL OF IT IS BUILT" in prompt:
        SAID.append("planner")
        reply = {"tool": "amend", "edits": EDITS}
    elif "THE CHANGE UNDER REVIEW" in prompt:
        SAID.append("reviewer")
        reply = {"tool": "verdict", "pass": True, "issues": []}
    elif "THIS BUILD IS A CHANGE" in prompt:
        SAID.append("builder")
        reply = {"tool": "run_action", "action": "counterbore", "plan_step": 5,
                 "args": {"body_name": "Lid", "center_x_mm": 20, "center_y_mm": 10,
                          "clearance_dia_mm": 3.4, "head_dia_mm": 6,
                          "head_depth_mm": 2}}
    else:
        SAID.append("inspector")
        reply = {"tool": "verdict", "pass": True, "issues": []}
    return json.dumps({"thought": "scripted", **reply})


_real = pipeline.call_vision_model
pipeline.call_vision_model = by_prompt
try:
    _summary = pipeline.run_from(sess, "amend", "Add an M3 counterbore to the hole.",
                                 user_words="counterbore the screw hole")
finally:
    pipeline.call_vision_model = _real
_now = llm.get_fusion_state()["state"]
check("one planner call, one review, one builder call, one look: four calls",
      SAID == ["planner", "reviewer", "builder", "inspector"], SAID)
check("the part has its counterbore, built onto it: the log grew by one feature",
      body(_now, "Lid")["through_holes"] == 1
      and body(_now, "Lid")["volume_cm3"] < _before["volume_cm3"]
      and llm.timeline_len(_now) == _tl_before + 1, (body(_now, "Lid"), _now.get("timeline")))
check("the summary says what changed and that it can be undone",
      _summary.startswith("Changed the part: added step 5") and "undo" in _summary, _summary)
check("the session holds the changed plan and recipe, and the one before it",
      len(sess.plan["steps"]) == 5 and [e["plan_step"] for e in sess.recipe] == [1, 2, 3, 4, 5]
      and sess.previous and len(sess.previous["plan"]["steps"]) == 4
      and sess.ended == "completed", (sess.plan["steps"], sess.previous))
_rows = ledger.read()
check("the ledger records it as an amendment, with the instruction",
      _rows and _rows[-1].entry == "amend"
      and "counterbore" in _rows[-1].instruction, _rows[-1:] if _rows else None)

_undone = pipeline.run_from(sess, "undo")
_back = llm.get_fusion_state()["state"]
check("undo puts the part back exactly, with no model call",
      _undone.startswith("Undid the last change")
      and body(_back, "Lid")["volume_cm3"] == _before["volume_cm3"]
      and llm.timeline_len(_back) == _tl_before, (_undone, body(_back, "Lid")))
check("  ...and the plan and recipe with it, and there is nothing left to undo",
      sess.plan["steps"] == PLATE["steps"] and len(sess.recipe) == 4
      and sess.previous is None
      and "no change to undo" in pipeline.entry_refusal(sess, "undo"))

# A change that is only a parameter the build READS: the plate made 6 mm
# thick. Every step from the block on is replayed at the new size, so the
# builder is never called; undo then sets the old value back and replays.
SAID.clear()
EDITS = [{"op": "parameter", "name": "plate_t", "value_mm": 6}]
pipeline.call_vision_model = by_prompt
try:
    _thick = pipeline.run_from(sess, "amend", "Make the plate 6 mm thick.")
finally:
    pipeline.call_vision_model = _real
_now = llm.get_fusion_state()["state"]
check("a parameter change is replayed through every step that reads it, with "
      "no builder call",
      SAID == ["planner", "reviewer", "inspector"]
      and body(_now, "Lid")["bounding_box_mm"]["max"][2] == 6.0
      and body(_now, "Lid")["through_holes"] == 1
      and next(p["value_mm"] for p in _now["parameters"] if p["name"] == "plate_t") == 6.0,
      (SAID, body(_now, "Lid"), _thick))
check("  ...and the recipe keeps the new value for the next replay",
      "6" in str(sess.recipe[0]["args"]["values_mm"]), sess.recipe[0])
pipeline.run_from(sess, "undo")
_back = llm.get_fusion_state()["state"]
check("undo sets the parameter back and the plate is 4 mm again",
      body(_back, "Lid")["bounding_box_mm"]["max"][2] == 4.0
      and next(p["value_mm"] for p in _back["parameters"] if p["name"] == "plate_t") == 4.0,
      (body(_back, "Lid"), _back.get("parameters")))

# A change that ADDS a parameter: the recess depth, named, and used by the new
# step. Undo has to take the parameter away with the step.
SAID.clear()
EDITS = [{"op": "parameter", "name": "head_depth", "value_mm": 2,
          "description": "the M3 head recess"},
         {"op": "insert", "after": 4,
          "step": "[counterbore] 'Lid' an M3 head recess head_depth deep at (20, 10)"}]
pipeline.call_vision_model = by_prompt
try:
    pipeline.run_from(sess, "amend", "Add an M3 counterbore, its depth a parameter.")
finally:
    pipeline.call_vision_model = _real
_now = llm.get_fusion_state()["state"]
check("a change that adds a parameter sets it in the document",
      "head_depth" in [p["name"] for p in _now["parameters"]]
      and body(_now, "Lid")["volume_cm3"] < _before["volume_cm3"],
      (_now.get("parameters"), body(_now, "Lid")))
check("  ...the parameters entry it does not set is left exactly as it was",
      sess.recipe[0] == sess.previous["recipe"][0], (sess.recipe[0], sess.previous["recipe"][0]))
pipeline.run_from(sess, "undo")
_back = llm.get_fusion_state()["state"]
check("  ...and undo takes the parameter away with the step",
      [p["name"] for p in _back["parameters"]] == ["plate_t"]
      and body(_back, "Lid")["volume_cm3"] == _before["volume_cm3"],
      (_back.get("parameters"), body(_back, "Lid")))

KERNEL.stop()
raise SystemExit(report(min_checks=86))
