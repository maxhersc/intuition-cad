"""`image_kind` — what a user-supplied reference image IS (CANVAS.md, commit 1).

Until the canvas, every image a user supplied was a photograph, and four
prompts said so: "the user attached the photo", "the part must read as THAT
object", "what it is made of is evidence". Two new kinds make those sentences
wrong, and a prompt asserting something false about the harness is the one
fault nothing else catches:

  * a SKETCH is intent, not measurement — a hand drawing is not to scale;
  * an ANNOTATION is the part as it ALREADY stands with marks on it. Read as
    "the part to make", it sends the planner to rebuild the existing part,
    and shown as the reviewers' WANTED cell it asks them to compare the build
    with its own old render.

The default must stay exactly what it was: a photo, described as before.
"""

import inspect
import json
from pathlib import Path

from _harness import check, report, section

import gui_bridge
import one_agent  # noqa: E402
import pipeline
import session as design_session

import recipe_runs  # noqa: E402
import runtime  # noqa: E402

# The harness's source, with what moved out of pipeline.py (PIPELINE_REMOVAL.md).
SRC = "\n".join(inspect.getsource(m) for m in (pipeline, runtime, recipe_runs))
HERE = Path(__file__)


def ctx(kind="photo", researched=False, with_image=True):
    c = pipeline.PipelineContext(brief="a bracket",
                                 reference_image=HERE if with_image else None)
    c.image_kind = kind
    c.photo_is_researched = researched
    return c


section("what the agent is told the image is")
# The stage prompts said it until they were removed (PIPELINE_REMOVAL.md);
# the one agent's context says it now (`one_agent.image_note`).
check("the four kinds are the ones the bridge may send",
      pipeline.IMAGE_KINDS == ("photo", "sketch", "annotation", "board"))


def told(kind, researched=False):
    s = design_session.DesignSession(id=f"told-{kind}", brief="b", reference_image=str(HERE),
                                     image_kind=kind, photo_is_researched=researched)
    return one_agent._context_text(pipeline, "make it", [], s)


check("a photo is described exactly as it was", "A REFERENCE PHOTO is attached to this "
      "design (the person's)." in told("photo"))
check("a sketch is the person's drawing, intent and not measurements, every drawn feature kept",
      "SKETCH the person drew" in told("sketch") and "INTENT, not measurements" in told("sketch")
      and "EVERY feature drawn" in told("sketch") and "REFERENCE PHOTO" not in told("sketch"))
check("an annotation is the part AS IT NOW STANDS, not a part to build, the marks locate",
      "AS IT NOW STANDS" in told("annotation") and "NOT a part to build" in told("annotation")
      and "WHERE the change goes" in told("annotation"))
check("a board picture is the board, not a part to build",
      "BOARD" in told("board") and "NOT a part to build" in told("board"))
check("a FETCHED photo is still a fetched photo whatever kind is set",
      "found by research" in told("annotation", researched=True)
      and "AS IT NOW STANDS" not in told("annotation", researched=True))

section("the transcript says which kind it has")
sketch, note = ctx("sketch"), ctx("annotation")
check("a photo's note is the one it always was",
      pipeline._using_reference_note(ctx()) == "Using the attached reference photo.")
check("a sketch is called a sketch, not a photo",
      "sketch" in pipeline._using_reference_note(sketch)
      and "photo" not in pipeline._using_reference_note(sketch))
check("an annotation is called what it is",
      "marked-up render" in pipeline._using_reference_note(note))
check("the run emits it from the helper, not a literal",
      'text="Using the attached reference photo."' not in SRC)

section("the reviewers' WANTED cell")
check("a photo and a sketch are what the user WANTS, so they are shown",
      ctx().wanted_photo() == HERE and ctx("sketch").wanted_photo() == HERE)
check("an annotation is the part as it stands, so it is not",
      note.wanted_photo() is None and note.ref_photo() == HERE,
      "the planner still sees it; only the comparison cell must not")
check("  ...unless the image is a fetched photo, which is never an annotation",
      ctx("annotation", researched=True).wanted_photo() == HERE)

section("the kind travels with the session")
sess = design_session.DesignSession(id="k", brief="b", reference_image=str(HERE))
check("a session's kind defaults to a photo", sess.image_kind == "photo")
sess.image_kind = "sketch"
back = design_session.DesignSession.from_dict(json.loads(json.dumps(sess.to_dict())))
check("  ...and survives the session file", back is not None
      and back.image_kind == "sketch")
old = sess.to_dict()
del old["image_kind"]
check("a session file from before the canvas still loads, as a photo",
      design_session.DesignSession.from_dict(old).image_kind == "photo")
bad = sess.to_dict()
bad["image_kind"] = 3
check("a kind of the wrong JSON type is not a session we can read",
      design_session.DesignSession.from_dict(bad) is None)
check("a run's context starts from the session's kind",
      pipeline._context_from_session(sess).image_kind == "sketch")
absorbed = design_session.DesignSession(id="a", brief="b")
pipeline._absorb(absorbed, ctx("annotation"), "completed")
check("  ...and the session takes it back when the run ends",
      absorbed.image_kind == "annotation")

section("handle_input sets the kind, and only a new image does")
real_lead = one_agent.turn
try:
    one_agent.turn = lambda _pl, text, hist, sess, ref=None: pipeline.LeadResult(
        "chat", "ok", tool="chat")
    pipeline.get_session("kind-a")
    pipeline.handle_input("hi", [], reference_image=HERE, session="kind-a",
                          image_kind="sketch")
    check("an attached sketch is recorded on the session",
          pipeline.get_session("kind-a").image_kind == "sketch")
    pipeline.handle_input("make it taller", [], session="kind-a")
    check("a turn with NO image leaves it: the stored sketch is still a sketch",
          pipeline.get_session("kind-a").image_kind == "sketch")
    pipeline.handle_input("hi", [], reference_image=HERE, session="kind-a")
    check("a new image with no kind is a photo, as /image always was",
          pipeline.get_session("kind-a").image_kind == "photo")
    pipeline.handle_input("hi", [], reference_image=HERE, session="kind-a",
                          image_kind="hologram")
    check("an unknown kind is a photo, never an error and never trusted",
          pipeline.get_session("kind-a").image_kind == "photo")
finally:
    one_agent.turn = real_lead

section("a fresh design keeps the kind through start_new_design")
fresh = design_session.DesignSession(id="fresh", brief="old", image_kind="annotation")
ctx_new, made_new = one_agent.begin_turn(pipeline, "new part", fresh, HERE)
check("the one agent reads the kind BEFORE start_new_design resets the session",
      made_new and ctx_new.image_kind == "annotation", ctx_new.image_kind)

section("the bridge")
run_src = inspect.getsource(gui_bridge.Bridge._run) if hasattr(
    gui_bridge, "Bridge") else ""
params = inspect.signature(gui_bridge.Bridge._run).parameters
check("_run takes the kind and defaults it, so an older app still works",
      "image_kind" in params and params["image_kind"].default == "photo")
check("a photo is called exactly as before: no new argument for a caller that "
      "predates the canvas",
      'image_kind != "photo"' in run_src)
check("the protocol documents the field",
      '"image_kind"' in (gui_bridge.__doc__ or ""))

# The stage prompts' checks were deleted with the stages and the one agent's
# added in their place (PIPELINE_REMOVAL.md): 37 checks became 27.
raise SystemExit(report(min_checks=25))
