"""Picked faces edited as numbers on the recipe (face_edit.py, FRONTIER.md 6.10).

No kernel and no model: the pipeline is a stand-in that records what `serve`
asks of it, so a test can say "no model was called" and mean it, and the one
model call the ambiguous path may make is a function the test supplies.

The descriptors are the kernel's own, as `test_face_origin` uses them (an
80 x 40 x 10 block with R4 corners, two Ø8 holes in ONE `hole` action, a pocket,
a cut opening). The cases that can fail:
  * two holes, one action: "this hole 10 mm" must change ONE of them;
  * a sentence with a word the grammar does not know is ambiguous, never guessed;
  * a model answer that names an action no picked face names, or a number on an
    action that also made faces the user did not pick, is not applied;
  * a face `face_origin` does not place exactly sends the turn to the lead.

The real kernel half is test_kernel_face_edit.
"""
import json
from types import SimpleNamespace

from _harness import check, report, section

import face_edit as fe
import face_origin as fo
import rewind_edit
import session as design_session

BODY = "P"
RECIPE = [
    {"action": "extrude_rectangle", "plan_step": 1,
     "args": {"body_name": BODY, "length_mm": 80, "width_mm": 40, "height_mm": 10,
              "corner_r_mm": 4}},
    {"action": "hole", "plan_step": 2,
     "args": {"body_name": BODY, "center_x_mm": -25, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}},
    {"action": "cut_pocket", "plan_step": 3,
     "args": {"body_name": BODY, "center_x_mm": 0, "center_y_mm": 10, "length_mm": 20,
              "width_mm": 10, "depth_mm": 4}},
    {"action": "extrude_rectangle", "plan_step": 4,
     "args": {"body_name": BODY, "length_mm": 10, "width_mm": 6, "height_mm": 20,
              "center_y_mm": -10, "operation": "cut", "base_z_mm": -5}},
]


def face(kind, bbox, **kw):
    return {"body": BODY, "index": 0, "kind": kind, "bbox_mm": bbox, **kw}


# The kernel's own descriptors for the part, as test_face_origin has them.
HOLE_L = face("cylinder", [-29, -4, 0, -21, 4, 10], radius_mm=4.0, concave=True,
              axis=[0, 0, 1], axis_point_mm=[-25, 0, -1], centroid_mm=[-25, 0, 5])
HOLE_R = face("cylinder", [21, -4, 0, 29, 4, 10], radius_mm=4.0, concave=True,
              axis=[0, 0, 1], axis_point_mm=[25, 0, -1], centroid_mm=[25, 0, 5])
TOP = face("plane", [-40, -20, 10, 40, 20, 10], normal=[0, 0, 1])
BOTTOM = face("plane", [-40, -20, 0, 40, 20, 0], normal=[0, 0, -1])
SIDE_X = face("plane", [40, -16, 0, 40, 16, 10], normal=[1, 0, 0])
CORNER = face("cylinder", [36, 16, 0, 40, 20, 10], radius_mm=4.0, concave=False,
              axis=[0, 0, 1], axis_point_mm=[36, 16, 0])
FLOOR = face("plane", [-10, 5, 6, 10, 15, 6], normal=[0, 0, 1])
WALL = face("plane", [-10, 5, 6, -10, 15, 10], normal=[1, 0, 0])
CUT_WALL = face("plane", [-5, -13, 0, 5, -13, 10], normal=[0, 1, 0])

PLAN = {"design_intent": {"archetype": "a block"}, "parameters": [],
        "steps": ["1. [extrude_rectangle] block", "2. [hole] two holes",
                  "3. [cut_pocket] pocket", "4. [extrude_rectangle] opening"]}
PARAMS = fo.parameter_table(PLAN)


def recipe():
    return [{**e, "args": dict(e["args"])} for e in RECIPE]


def placed(*faces, rec=None):
    got = fe.place(rec or recipe(), list(faces), PARAMS)
    assert got is not None, faces
    return got


def run(text, *faces, rec=None, plan=None):
    rec = rec or recipe()
    return fe.decide(text, placed(*faces, rec=rec), rec, plan or PLAN)


def numbers(decision):
    return {(c["entry"], c["slot"]): c["to"] for c in decision.changes
            if c["change"] == "number"}


def splits(decision):
    return [(c["entry"], c["centre"], c["set"]) for c in decision.changes
            if c["change"] == "split"]


# ═════════════════════════════════════════════════════════════════════════════
section("the words: a closed grammar, and a word it does not know is ambiguity")

kinds = {
    "3 mm thicker": ("size_by", 3), "make it 2.5mm taller": ("size_by", 2.5),
    "1 mm smaller": ("size_by", -1), "increase by 4": ("size_by", 4),
    "make this hole 10 mm": ("size_to", 10), "Ø12": ("size_to", 12),
    "set the diameter to 6 mm": ("size_to", 6), "make it 12 mm thick": ("size_to", 12),
    "move this hole 5 mm to the right": ("move_by", None),
    "shift it 2 mm toward the front": ("move_by", None),
    "move this hole to x 10 y 5": ("move_to", None),
    "move this to (10, 5)": ("move_to", None),
}
for text, (kind, amount) in kinds.items():
    got = fe.parse(text)
    check(f"\"{text}\" is {kind}", got is not None and got.kind == kind
          and (amount is None or got.amount == amount), got)
for text in ("move this hole to the port", "a bit thicker", "make it bigger",
             "make this hole 10", "3 mm thicker to 12", "move it 5 mm", "thicker by 3 smaller",
             "move to x 10 y", "make this hole 0 mm", "make the top 3 mm thicker",
             "increase by 3 and 4", "move left and right 5 mm"):
    check(f"\"{text}\" is not read", fe.parse(text) is None, fe.parse(text))
by = fe.parse("move this hole 5 mm to the right")
check("a direction is signed on the part's own axes: right is +X, front is -Y",
      (by.x, by.y) == (5, 0) and (fe.parse("2 mm to the front").x if False else
                                  fe.parse("shift 2 mm to the front").y) == -2)
to = fe.parse("move to x=10")
check("a position can name one axis and leaves the other", (to.x, to.y) == (10, None))
check("a feature noun is kept, so it can be checked against the face",
      fe.parse("make this fillet 2 mm").nouns == {"fillet_edges"})
check("what looks like an edit and what does not",
      fe.may_be_an_edit("3 mm thicker") and fe.may_be_an_edit("move this hole")
      and not fe.may_be_an_edit("why is this here") and not fe.may_be_an_edit("add a 2 mm fillet")
      and not fe.may_be_an_edit("drill 3 more holes") and not fe.may_be_an_edit("add a lid 3 mm"))

# ═════════════════════════════════════════════════════════════════════════════
section("a hole: its size, and ONE of two identical holes")

d = run("make this hole 10 mm", HOLE_R)
check("one of two holes: that centre becomes a hole of its own at Ø10",
      d.kind == "edit" and splits(d) == [(2, 2, {"dia_mm": 10.0})] and not numbers(d), d)
after = rewind_edit.apply(recipe(), PLAN, d.changes)
holes = [e["args"] for e in after.recipe if e["action"] == "hole"]
check("  ...and the other keeps Ø8 at its own centre (the change touched one)",
      len(holes) == 2 and holes[0]["dia_mm"] == 8 and holes[0]["center_x_mm"] == -25
      and holes[1]["dia_mm"] == 10 and holes[1]["center_x_mm"] == 25, holes)
d = run("make this hole 10 mm", HOLE_L)
check("the left one is centre 1, and the right hole stays",
      splits(d) == [(2, 1, {"dia_mm": 10.0})], d)
d = run("make these 11 mm", HOLE_L, HOLE_R)
check("BOTH holes picked: one number on the action, no split",
      d.kind == "edit" and numbers(d) == {(2, "dia_mm"): 11.0} and not splits(d), d)
d = run("2 mm bigger", HOLE_R)
check("a relative size is on the diameter: Ø8 + 2 = Ø10",
      splits(d) == [(2, 2, {"dia_mm": 10.0})], d)
d = run("Ø7", HOLE_L)
check("a diameter symbol is a total", splits(d) == [(2, 1, {"dia_mm": 7.0})], d)
d = run("make the radius 3 mm", HOLE_R)
check("a total radius is twice that diameter", splits(d) == [(2, 2, {"dia_mm": 6.0})], d)
d = run("thicker by 2", HOLE_R)
check("a word for another dimension on a hole is not guessed",
      d.kind == "ambiguous", d)
d = run("20 mm smaller", HOLE_R)
check("a diameter that would reach 0 is refused with the reason, not clamped",
      d.kind == "refuse" and "dia_mm" in d.why, d)

section("moving a hole")
d = run("move this hole 5 mm to the right", HOLE_R)
check("by a distance: the picked centre moves, as a split of its own",
      splits(d) == [(2, 2, {"center_x_mm": 30.0})], d)
d = run("move this hole to x 10 y 5", HOLE_L)
check("to a position: both coordinates",
      splits(d) == [(2, 1, {"center_x_mm": 10.0, "center_y_mm": 5.0})], d)
d = run("move this hole to x 10", HOLE_R)
check("to one coordinate: the other is left alone",
      splits(d) == [(2, 2, {"center_x_mm": 10.0})], d)
d = run("move this hole 3 mm to the back", HOLE_R)
check("toward the back is +Y", splits(d) == [(2, 2, {"center_y_mm": 3.0})], d)
d = run("move this hole to (25, 0)", HOLE_R)
check("already there is a refusal, not an empty change", d.kind == "refuse", d)
d = run("move these 5 mm to the right", HOLE_L, HOLE_R)
check("all of an action's holes moved together is not a thing it reads",
      d.kind == "ambiguous", d)
d = run("move this hole to the port", HOLE_R)
check("a place only the part knows (the port) is ambiguous: the model's",
      d.kind == "ambiguous" and "not a size or a move" in d.why, d)
one = recipe()
one[1]["args"].pop("more_centers_mm")
d = run("move this hole 4 mm to the left", HOLE_L, rec=one)
check("a hole with one centre moves by numbers on the action itself",
      d.kind == "edit" and numbers(d) == {(2, "center_x_mm"): -29.0} and not splits(d), d)
d = run("make this fillet 2 mm", HOLE_R)
check("a noun for another kind of feature than the one picked is ambiguous",
      d.kind == "ambiguous", d)

# ═════════════════════════════════════════════════════════════════════════════
section("a block's faces: push or pull one, the opposite stays")

d = run("3 mm thicker", TOP)
check("the top moves up: height + 3", numbers(d) == {(1, "height_mm"): 13.0}, d)
d = run("3 mm thicker", BOTTOM)
check("the bottom moves down: the base drops 3 and the height grows 3",
      numbers(d) == {(1, "height_mm"): 13.0, (1, "base_z_mm"): -3.0}, d)
d = run("2 mm thinner", TOP)
check("thinner pulls the top in", numbers(d) == {(1, "height_mm"): 8.0}, d)
d = run("5 mm longer", SIDE_X)
check("a +X side out: length + 5 and the centre moves half of it",
      numbers(d) == {(1, "length_mm"): 85.0, (1, "center_x_mm"): 2.5}, d)
d = run("make it 12 mm thick", TOP)
check("a total height", numbers(d) == {(1, "height_mm"): 12.0}, d)
d = run("make it 12 mm thick", BOTTOM)
check("a total with the bottom picked keeps the TOP where it was",
      numbers(d) == {(1, "height_mm"): 12.0, (1, "base_z_mm"): -2.0}, d)
d = run("make it 90 mm long", SIDE_X)
check("a total length keeps the opposite face: centre = -40 + 45",
      numbers(d) == {(1, "length_mm"): 90.0, (1, "center_x_mm"): 5.0}, d)
check("a total with no dimension named is ambiguous (which one?)",
      run("make it 12 mm", TOP).kind == "ambiguous")
check("a word for the wrong axis is ambiguous: thicker on a side face",
      run("3 mm thicker", SIDE_X).kind == "ambiguous")
check("a total for the wrong axis is ambiguous: tall on a side face",
      run("make it 12 mm tall", SIDE_X).kind == "ambiguous")
check("two faces that set the same number are ambiguous, not merged (top and "
      "bottom both out would be +6, not +3)",
      run("3 mm thicker", TOP, BOTTOM).kind == "ambiguous")
check("a thinning past the part is refused", run("10 mm thinner", TOP).kind == "refuse")
check("a rounded corner and a cut opening's wall are not served by number",
      run("3 mm bigger", CORNER).kind == "ambiguous"
      and run("3 mm bigger", CUT_WALL).kind == "ambiguous")
check("moving is served for holes only", run("move 2 mm to the right", TOP).kind == "ambiguous")

section("a pocket's floor, a fillet, a chamfer")
d = run("2 mm deeper", FLOOR)
check("deeper on a floor: depth 4 -> 6", numbers(d) == {(3, "depth_mm"): 6.0}, d)
d = run("make the pocket 3 mm deep", FLOOR)
check("a total depth", numbers(d) == {(3, "depth_mm"): 3.0}, d)
check("a pocket WALL has no number of its own here", run("2 mm deeper", WALL).kind == "ambiguous")
with_fillet = recipe() + [{"action": "fillet_edges", "plan_step": 5,
                           "args": {"body_name": "P", "radius_mm": 1.5, "where": "top"}}]
plan5 = {**PLAN, "steps": PLAN["steps"] + ["5. [fillet_edges] top"]}
ROUND = face("cylinder", [-40, -20, 8.5, 40, -18.5, 10], radius_mm=1.5, concave=False,
             axis=[1, 0, 0], axis_point_mm=[0, -18.5, 8.5])
d = fe.decide("make this fillet 3 mm", fe.place(with_fillet, [ROUND], PARAMS),
              with_fillet, plan5)
check("a fillet's radius is set", d.kind == "edit" and numbers(d) == {(5, "radius_mm"): 3.0}, d)

# ═════════════════════════════════════════════════════════════════════════════
section("a face that is not placed exactly is not served")
FOREIGN = face("plane", [0, 0, 77, 5, 5, 77], normal=[0, 0, 1])
check("a face no action claims places nothing", fe.place(recipe(), [FOREIGN], PARAMS) is None)
check("  ...and one unplaced face spoils a selection that is otherwise placed",
      fe.place(recipe(), [HOLE_R, FOREIGN], PARAMS) is None)
twin = recipe() + [dict(RECIPE[0], plan_step=5)]
check("a face two actions could have made places nothing",
      fe.place(twin, [TOP], PARAMS) is None)
check("two descriptors of one feature are one placed face",
      len(fe.place(recipe(), [HOLE_R, dict(HOLE_R, index=9)], PARAMS)) == 1)
check("no recipe, no placement", fe.place([], [HOLE_R], PARAMS) is None)

section("a slot that is a parameter keeps its number, and says it no longer follows")
param_rec = recipe()
param_rec[0]["args"]["height_mm"] = "plate_t"
param_plan = {**PLAN, "parameters": [{"name": "plate_t", "value_mm": 10}]}
got = fe.place(param_rec, [TOP], fo.parameter_table(param_plan))
d = fe.decide("3 mm thicker", got, param_rec, param_plan)
check("the number is worked from the parameter's value",
      numbers(d) == {(1, "height_mm"): 13.0}, d)
check("  ...and the user is told the slot stopped following it",
      any("plate_t" in n and "no longer follows" in n for n in d.notes), d.notes)
unreadable = recipe()
unreadable[0]["args"]["height_mm"] = "mystery"
check("a slot the harness cannot read places nothing, so nothing is guessed",
      fe.place(unreadable, [TOP], PARAMS) is None)

# ═════════════════════════════════════════════════════════════════════════════
section("the one model call, and what is accepted from it")

PL = placed(HOLE_R)
FACE_LINES = ["1. body 'P': hole Ø8"]


def model_says(obj_or_text):
    sent = []

    def ask(prompt):
        sent.append(prompt)
        return obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
    return ask, sent


def choose(answer, *faces):
    ask, sent = model_says(answer)
    got = fe.choose(ask, "move this hole to the port", FACE_LINES, placed(*(faces or (HOLE_R,))),
                    recipe(), PLAN)
    return got, sent


good = {"decision": "edit", "changes": [
    {"change": "split", "entry": 2, "centre": 2,
     "set": {"center_x_mm": 12.5, "center_y_mm": 7}}]}
d, sent = choose(good)
check("a split of the picked centre, with numbers, is accepted — after ONE call",
      d.kind == "edit" and len(sent) == 1 and splits(d) == [(2, 2, good["changes"][0]["set"])], d)
check("  ...the prompt names the faces, the numbered recipe and the action's slots",
      "move this hole to the port" in sent[0] and "2. [hole]" in sent[0]
      and "dia_mm (mm)" in sent[0] and "body 'P'" in sent[0])
d, _ = choose("thinking {not json}\n```json\n" + json.dumps(good) + "\n```")
check("the answer is found among prose", d.kind == "edit")
for label, bad in {
        "an entry no picked face names":
            {"decision": "edit", "changes": [{"change": "number", "entry": 1,
                                              "slot": "height_mm", "to": 5}]},
        "an add (the model never adds an action)":
            {"decision": "edit", "changes": [{"change": "add", "after": 2,
                                              "action": "hole", "slots": {"dia_mm": 3}}]},
        "a remove": {"decision": "edit", "changes": [{"change": "remove", "entry": 2}]},
        "a parameter": {"decision": "edit", "changes": [
            {"change": "number", "parameter": "plate_t", "to": 5}]},
        "a value that is not a number":
            {"decision": "edit", "changes": [{"change": "split", "entry": 2, "centre": 2,
                                              "set": {"dia_mm": "wider"}}]},
        "a bool for a number":
            {"decision": "edit", "changes": [{"change": "number", "entry": 2,
                                              "slot": "dia_mm", "to": True}]},
        "a split of a centre that was not picked":
            {"decision": "edit", "changes": [{"change": "split", "entry": 2, "centre": 1,
                                              "set": {"dia_mm": 9}}]},
        "a number on a hole action that made a hole the user did not pick":
            {"decision": "edit", "changes": [{"change": "number", "entry": 2,
                                              "slot": "dia_mm", "to": 9}]},
        "a slot the action does not have":
            {"decision": "edit", "changes": [{"change": "split", "entry": 2, "centre": 2,
                                              "set": {"colour_mm": 9}}]},
        "no changes": {"decision": "edit", "changes": []},
        "too many": {"decision": "edit", "changes": [good["changes"][0]] * 4},
        "no decision": {"changes": good["changes"]},
        "prose only": "I would move it to the port."}.items():
    d, sent = choose(bad)
    check(f"NOT APPLIED: {label}; the user is asked, after one call",
          d.kind == "ask" and d.question and not d.changes and len(sent) == 1, (d.kind, d.why))
d, _ = choose({"decision": "edit", "changes": [{"change": "number", "entry": 2,
                                                 "slot": "dia_mm", "to": 9}]}, HOLE_L, HOLE_R)
check("  ...but the same number is fine when BOTH holes were picked", d.kind == "edit", d)
d, _ = choose({"decision": "ask", "question": "Which port?"})
check("the model may ask, in its own words", d.kind == "ask" and d.question == "Which port?")
d, _ = choose({"decision": "cannot", "reason": "that adds a feature"})
check("the model may say it is not a change of a number", d.kind == "cannot")


def boom(prompt):
    raise RuntimeError("504")


d = fe.choose(boom, "x", FACE_LINES, PL, recipe(), PLAN)
check("a model that fails is a question for the user, not a crash", d.kind == "ask")


class Cancelled(Exception):
    pass


try:
    fe.choose(lambda prompt: (_ for _ in ()).throw(Cancelled()), "x", FACE_LINES, PL, recipe(),
              PLAN, passthrough=(Cancelled,))
    passed = False
except Cancelled:
    passed = True
check("a cancel is raised as it always was", passed)

# ═════════════════════════════════════════════════════════════════════════════
section("serve: what a turn does")


class EntryRefused(Exception):
    pass


class Cancel(Exception):
    pass


def world(*, model=None, answers=(), refusal="", run_error=None):
    """A stand-in pipeline that records what was asked of it."""
    log = SimpleNamespace(model=[], runs=[], asked=[], notes=[], saved=0, synced=0)

    def call_vision_model(prompt, image=None, text_model=None):
        log.model.append(prompt)
        if model is None:
            raise AssertionError("a model was called")
        return model if isinstance(model, str) else json.dumps(model)

    def run_from(sess, start, instruction="", **kw):
        log.runs.append((start, instruction, kw))
        if run_error:
            raise EntryRefused(run_error)
        return "Changed the part: ..."

    answered = list(answers)

    def ask_user(question):
        log.asked.append(question)
        return answered.pop(0) if answered else ""

    class _Scope:
        def __init__(self, name): log.scope = name
        def __enter__(self): return self
        def __exit__(self, *a): return False

    p = SimpleNamespace(
        sync_session=lambda s: setattr(log, "synced", log.synced + 1),
        _save_between_runs=lambda s: None, _heal_recipe_labels=lambda s: None,
        amend_refusal=lambda s: refusal, _face_lines=lambda s: FACE_LINES,
        emit=lambda kind, **kw: log.notes.append((kind, kw)), run_from=run_from,
        EntryRefused=EntryRefused, ask_user=ask_user, PipelineCancelled=Cancel,
        llm=SimpleNamespace(usage_scope=_Scope), call_vision_model=call_vision_model,
        model_for=lambda name: "model")
    return p, log


def session(*faces, rec=None):
    return design_session.DesignSession(
        id="fe", brief="a block", plan=json.loads(json.dumps(PLAN)),
        recipe=recipe() if rec is None else rec, selected_faces=list(faces), ended="completed",
        sync=design_session.MATCH)


p, log = world()
got = fe.serve(p, "make this hole 10 mm", session(HOLE_R))
check("an unambiguous instruction runs a rewind with the numbers, and calls NO model",
      got.ran and got.text.startswith("Changed the part") and log.model == []
      and len(log.runs) == 1 and log.runs[0][0] == "rewind"
      and log.runs[0][2]["changes"] == [{"change": "split", "entry": 2, "centre": 2,
                                         "set": {"dia_mm": 10.0}}]
      and log.runs[0][2]["user_words"] == "make this hole 10 mm" and log.asked == [], log.runs)
check("  ...and the user is told what it was read as",
      any(k == "note" and "centre 2" in kw["text"] and "dia_mm -> 10" in kw["text"]
          for k, kw in log.notes), log.notes)

p, log = world()
got = fe.serve(p, "make this hole 10 mm", session())
check("no picked face: nothing is handled, nothing asked of the pipeline",
      not got.handled and got.words == "" and log.runs == [] and log.synced == 0)
p, log = world()
got = fe.serve(p, "make this hole 10 mm", session(HOLE_R, rec=[]))
check("no recipe: the lead's", not got.handled and log.runs == [])
for text in ("why is there a hole here", "add a 2 mm fillet here", "thanks"):
    p, log = world()
    got = fe.serve(p, text, session(HOLE_R))
    check(f"\"{text}\" is not an edit: the lead's, with no model and no sync",
          not got.handled and log.model == [] and log.synced == 0)
p, log = world()
got = fe.serve(p, "make this hole 10 mm", session(HOLE_R, FOREIGN))
check("a face that is not placed exactly: the lead's, with no model, no run",
      not got.handled and log.model == [] and log.runs == [] and log.asked == [])
p, log = world(refusal="the open document is not this design")
got = fe.serve(p, "make this hole 10 mm", session(HOLE_R))
check("a part the harness cannot rewind now: the lead explains, not this",
      not got.handled and log.runs == [] and log.model == [])
p, log = world(run_error="entry 2 would not build (hole off the plate)")
got = fe.serve(p, "make this hole 10 mm", session(HOLE_R))
check("a change the catalog refuses is said in the reply, nothing else tried",
      not got.ran and "would not build" in got.text and got.handled and log.model == [])
p, log = world()
got = fe.serve(p, "20 mm thinner", session(TOP))
check("a refusal of the arithmetic is the reply, with no run and no model",
      got.handled and not got.ran and "above 0" in got.text and log.runs == [] and log.model == [])

p, log = world(model=good)
got = fe.serve(p, "move this hole to the port", session(HOLE_R))
check("AMBIGUOUS: exactly one model call, then the rewind with the model's numbers",
      got.ran and len(log.model) == 1 and len(log.runs) == 1
      and log.runs[0][2]["changes"] == good["changes"] and log.scope == "faceEdit"
      and log.asked == [], (log.model, log.runs))
p, log = world(model={"decision": "cannot", "reason": "adds a feature"})
got = fe.serve(p, "move this hole to the port", session(HOLE_R))
check("the model saying it is something else sends the turn to the lead, unchanged",
      not got.handled and got.words == "" and log.asked == [] and log.runs == []
      and len(log.model) == 1)
p, log = world(model={"decision": "ask", "question": "Which port?"},
               answers=["move it to x 40 y 0"])
got = fe.serve(p, "move this hole to the port", session(HOLE_R))
check("ASKED: the existing pause is used; the answer is read by the same grammar, "
      "with no second model call",
      got.ran and log.asked == ["Which port?"] and len(log.model) == 1
      and log.runs[0][2]["changes"] == [{"change": "split", "entry": 2, "centre": 2,
                                         "set": {"center_x_mm": 40.0}}],      # y was 0 already
      (log.asked, log.runs))
p, log = world(model={"decision": "ask", "question": "Which port?"}, answers=["the usb one"])
got = fe.serve(p, "move this hole to the port", session(HOLE_R))
check("an answer the grammar cannot read goes to the lead beside the original words, "
      "and nothing is run or asked of a model again",
      not got.handled and "move this hole to the port" in got.words
      and "Which port?" in got.words and "the usb one" in got.words
      and len(log.model) == 1 and log.runs == [])
p, log = world(model={"decision": "edit", "changes": [
    {"change": "remove", "entry": 2}]}, answers=["x 1 y 1"])
got = fe.serve(p, "move this hole to the port", session(HOLE_R))
check("an invalid model answer is not run: the user is asked instead",
      len(log.asked) == 1 and len(log.model) == 1 and not got.ran
      and all(r[2]["changes"] != [{"change": "remove", "entry": 2}] for r in log.runs))
p, log = world()
p.call_vision_model = lambda *a, **k: (_ for _ in ()).throw(Cancel())
try:
    fe.serve(p, "move this hole to the port", session(HOLE_R))
    passed = False
except Cancel:
    passed = True
check("a cancel during the model call propagates", passed)

raise SystemExit(report(min_checks=105))
