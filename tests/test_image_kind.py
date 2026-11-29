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
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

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


section("what the prompt says about the image")
check("the default is a photo, described exactly as it always was",
      pipeline.PipelineContext(brief="b").image_kind == "photo"
      and pipeline._photo_origin(ctx()) ==
      "The user attached the photo shown to you as an image.")
check("the four kinds are the ones the bridge may send",
      pipeline.IMAGE_KINDS == ("photo", "sketch", "annotation", "board"))
sketch, note = ctx("sketch"), ctx("annotation")
check("a sketch is described as drawn by the user, not as a photo",
      "drew the sketch" in pipeline._photo_origin(sketch)
      and "photo" not in pipeline._photo_origin(sketch))
check("an annotation is described as the part AS IT NOW STANDS",
      "AS IT NOW STANDS" in pipeline._photo_origin(note))
check("a FETCHED photo is still a fetched photo whatever kind is set",
      "fetched by the research stage"
      in pipeline._photo_origin(ctx("annotation", researched=True)))

PHOTO_TEXT = "The part must read as THAT object"
check("a photo keeps the sentence that is true of a photograph",
      pipeline._photo_use(ctx(), PHOTO_TEXT) == PHOTO_TEXT)
check("a fetched photo does too: it is evidence about an object",
      pipeline._photo_use(ctx("sketch", researched=True), PHOTO_TEXT) == PHOTO_TEXT)
check("a sketch REPLACES it: intent, not measurements, and the brief wins",
      "INTENT" in pipeline._photo_use(sketch, PHOTO_TEXT)
      and PHOTO_TEXT not in pipeline._photo_use(sketch, PHOTO_TEXT)
      and "brief" in pipeline._photo_use(sketch, PHOTO_TEXT))
check("an annotation REPLACES it: not a part to build, the marks locate",
      "NOT a part to build" in pipeline._photo_use(note, PHOTO_TEXT)
      and "WHERE" in pipeline._photo_use(note, PHOTO_TEXT)
      and PHOTO_TEXT not in pipeline._photo_use(note, PHOTO_TEXT))
check("the section is titled for what it holds",
      "REFERENCE PHOTO" in pipeline._reference_heading(ctx())
      and "REFERENCE SKETCH" in pipeline._reference_heading(sketch)
      and "MARKED-UP RENDER" in pipeline._reference_heading(note)
      and "REFERENCE PHOTO" in pipeline._reference_heading(
          ctx("sketch", researched=True)))

section("the transcript says which kind it has")
check("a photo's note is the one it always was",
      pipeline._using_reference_note(ctx()) == "Using the attached reference photo.")
check("a sketch is called a sketch, not a photo",
      "sketch" in pipeline._using_reference_note(sketch)
      and "photo" not in pipeline._using_reference_note(sketch))
check("an annotation is called what it is",
      "marked-up render" in pipeline._using_reference_note(note))
check("the run emits it from the helper, not a literal",
      'text="Using the attached reference photo."' not in SRC)

section("every prompt that carries the image goes through those helpers")
# The four sites were found by reading; this pins them, so a fifth added later
# with a hardcoded heading is caught the day it is written.
check("only _reference_heading may title the section by hand",
      SRC.count('_hr("REFERENCE PHOTO")') == 1,
      f"{SRC.count('_hr(\"REFERENCE PHOTO\")')} hardcoded headings")
check("  ...and the four stage prompts each use _photo_use",
      SRC.count("_photo_use(ctx,") >= 4, str(SRC.count("_photo_use(ctx,")))

prompt_photo = pipeline._materials_planning_prompt(ctx(), [])
prompt_note = pipeline._materials_planning_prompt(note, [])
check("a photo's materials prompt still tells the planner to read the material",
      "MADE OF is direct evidence" in prompt_photo
      and "REFERENCE PHOTO" in prompt_photo)
check("an annotation's does not, and says what the image is instead",
      "MADE OF is direct evidence" not in prompt_note
      and "MARKED-UP RENDER" in prompt_note and "NOT a part to build" in prompt_note)

section("the reviewers' WANTED cell")
check("a photo and a sketch are what the user WANTS, so they are shown",
      ctx().wanted_photo() == HERE and ctx("sketch").wanted_photo() == HERE)
check("an annotation is the part as it stands, so it is not",
      note.wanted_photo() is None and note.ref_photo() == HERE,
      "the planner still sees it; only the comparison cell must not")
check("  ...unless the image is a fetched photo, which is never an annotation",
      ctx("annotation", researched=True).wanted_photo() == HERE)
check("both review sites read wanted_photo, not ref_photo",
      SRC.count("review_image(ctx.wanted_photo())") == 2
      and "review_image(ctx.ref_photo())" not in SRC)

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

section("a fresh run keeps the kind through start_new_design")
seen = {}
real_metered, real_stages = pipeline._metered_run, pipeline._run_stages


@contextmanager
def fake_metered(brief, reference_image=None, *, session=None, ctx=None, **_):
    seen["ctx"] = ctx
    yield SimpleNamespace(ctx=ctx, log=lambda *a, **k: None, summary="built")


try:
    pipeline._metered_run = fake_metered
    pipeline._run_stages = lambda ctx, log, run: None
    fresh = design_session.DesignSession(id="fresh", brief="old",
                                         image_kind="annotation")
    pipeline.run_pipeline("new part", HERE, session=fresh)
    check("run_pipeline reads the kind BEFORE start_new_design resets the session",
          seen["ctx"].image_kind == "annotation", seen["ctx"].image_kind)
finally:
    pipeline._metered_run, pipeline._run_stages = real_metered, real_stages

section("the lead is told what the image is")
for kind, words in (("sketch", "sketch they drew"),
                    ("annotation", "no reason to start over"),
                    ("photo", "reference photo")):
    s = design_session.DesignSession(id="l", brief="b", reference_image=str(HERE),
                                     image_kind=kind)
    check(f"the lead's design block describes a {kind}",
          words in pipeline._lead_design_block(s, None))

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

raise SystemExit(report(min_checks=35))
