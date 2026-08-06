"""Cross-run lessons — what is admitted as evidence, and what is refused.

The dangerous direction here is admission, not omission. A lesson reaches the
builder's prompt as a statement about how this system fails, ahead of any
script it writes, and there is no review stage downstream of it — the same
asymmetry `revise.plan_edit` guards, and the reason `research.verify` exists at
all. A missed lesson costs nothing anyone will notice; a wrong one is a
confident instruction to every future build. So most of this module drives
inputs that must produce SILENCE.

Run logs are built for real here rather than described: `mine` reads a
directory layout the pipeline writes, and a test that mimed that layout would
pass while the reader and the writer disagreed. The shapes below are the six
that `run_builder` and `run_pipeline` actually log.

The last section drives the real `run_builder` prompt, because every check
above it passes with the block disconnected from the pipeline — the miss
CLAUDE.md records for `format_history`, the settled-row chip and the script
panel.
"""

import json
import shutil
import tempfile
from pathlib import Path

from _harness import check, report, section

import lessons
import llm
import pipeline

PARAM = "RuntimeError: 3 : param name is not valid"
PARAM_OTHER = "RuntimeError: 7 : param name is not valid"
CALLABLE = "TypeError: 'Point3D' object is not callable"
ATTR_A = "AttributeError: VisualStyles has no attribute 'deleteMe'"
ATTR_B = "AttributeError: VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'"

ROOT_TMP = Path(tempfile.mkdtemp(prefix="ai_cad_lessons_"))


def logs(spec: dict[str, list[tuple[str, dict]]]) -> Path:
    """Build a run-log tree: {run_id: [(agent, response_dict), ...]}."""
    where = ROOT_TMP / f"case{len(list(ROOT_TMP.iterdir()))}"
    for run_id, steps in spec.items():
        run_dir = where / run_id
        run_dir.mkdir(parents=True)
        for i, (agent, response) in enumerate(steps, 1):
            step = run_dir / f"{i:02d}_{agent}"
            step.mkdir()
            (step / "response.json").write_text(json.dumps(response))
            (step / "decision.json").write_text(json.dumps({"tool": "run_script"}))
    return where


def fail(error):
    return {"status": "failure", "error": error, "stdout": ""}


def block_with(value: str, log_dir: Path) -> str:
    """`lessons.block` with AI_CAD_LESSONS set to *value*, restored after."""
    import os
    saved = os.environ.get("AI_CAD_LESSONS")
    os.environ["AI_CAD_LESSONS"] = value
    try:
        return lessons.block(agent="geometryAgent", log_dir=log_dir)
    finally:
        if saved is None:
            os.environ.pop("AI_CAD_LESSONS", None)
        else:
            os.environ["AI_CAD_LESSONS"] = saved


# ═══════════════════════════════════════════════════════════════════════════
section("the bar is two DISTINCT runs")
# ═══════════════════════════════════════════════════════════════════════════

one_run = logs({"20260101_000001": [("geometryAgent", fail(PARAM))]})
check("a failure seen in one run is not a lesson",
      lessons.mine("geometryAgent", one_run) == [])

two_runs = logs({"20260101_000001": [("geometryAgent", fail(PARAM))],
                 "20260102_000001": [("geometryAgent", fail(PARAM))]})
got = lessons.mine("geometryAgent", two_runs)
check("a failure seen in two runs is a lesson", len(got) == 1, f"{got}")
check("...and it counts runs, not steps", got and got[0].count == 2)
check("...and it names them as evidence",
      got and got[0].runs == ["20260101_000001", "20260102_000001"], f"{got[0].runs}")

# The case that makes counting-by-run load-bearing rather than tidy. One logged
# run met `param name is not valid` 31 times in a row, and another sent an
# identical pointOnEdge(0.5) four times. Counting steps would promote a single
# bad afternoon into a standing instruction to every future build.
one_run_many = logs({"20260101_000001": [("geometryAgent", fail(PARAM))] * 31})
check("31 repeats inside ONE run are still one piece of evidence, not 31",
      lessons.mine("geometryAgent", one_run_many) == [])

mixed = logs({"20260101_000001": [("geometryAgent", fail(PARAM))] * 31,
              "20260102_000001": [("geometryAgent", fail(PARAM))] * 4})
got = lessons.mine("geometryAgent", mixed)
check("...and across two runs it counts 2, not 35",
      got and got[0].count == 2, f"{got[0].count if got else None}")

# ═══════════════════════════════════════════════════════════════════════════
section("what counts as the same failure")
# ═══════════════════════════════════════════════════════════════════════════

check("digits collapse, so the same error with a different index merges",
      lessons.signature(PARAM) == lessons.signature(PARAM_OTHER))
check("a line number does not split a lesson",
      lessons.signature('File "<fusion_script>", line 4\nTypeError: x')
      == lessons.signature('File "<fusion_script>", line 91\nTypeError: x'))
check("an absolute path does not split a lesson (it names a machine)",
      lessons.signature("/Users/ann/Library/x.py: RuntimeError: boom")
      == lessons.signature("/home/bo/.config/y.py: RuntimeError: boom"))
check("case and spacing do not split a lesson",
      lessons.signature("RuntimeError:   Boom") == lessons.signature("runtimeerror: boom"))

# The direction that must NOT merge. `has no attribute 'deleteMe'` and
# `has no attribute 'ShadedWithEdgesVisualStyle'` are different mistakes with
# different answers; merging them yields a lesson whose quoted example
# contradicts the runs behind it. Under-merging only costs a lesson nobody
# gets; over-merging teaches the wrong fix.
check("different missing attributes stay different lessons",
      lessons.signature(ATTR_A) != lessons.signature(ATTR_B))
check("different exception types stay different lessons",
      lessons.signature("RuntimeError: boom") != lessons.signature("TypeError: boom"))
check("an empty error has no signature", lessons.signature("") == "")
check("whitespace alone has no signature", lessons.signature("   \n  ") == "")

# ═══════════════════════════════════════════════════════════════════════════
section("only the harness's own record is read")
# ═══════════════════════════════════════════════════════════════════════════
# The premise of the whole module: a lesson is a count over what the harness
# observed, never over what an agent claimed. A successful step has nothing to
# teach, and neither does a step whose error field is empty or the wrong type.

noise = logs({
    "20260101_000001": [("geometryAgent", {"status": "failure", "error": ""}),
                        ("geometryAgent", {"status": "failure", "error": None}),
                        ("geometryAgent", {"status": "failure"})],
    "20260102_000001": [("geometryAgent", {"status": "failure", "error": ""}),
                        ("geometryAgent", {"status": "failure", "error": 42})],
})
check("a failure with no error text teaches nothing",
      lessons.mine("geometryAgent", noise) == [])

# Each of these carries a real error STRING, so the status is the only thing
# keeping it out. Written this way deliberately: the first version of this
# section used success steps with no error field at all, and passed with the
# status check deleted outright — it was asserting that a step with no error
# yields no lesson, which is a different and much weaker claim.
warned = logs({
    "20260101_000001": [("geometryAgent",
                         {"status": "success", "stdout": "ok", "error": PARAM})],
    "20260102_000001": [("geometryAgent",
                         {"status": "success", "stdout": "ok", "error": PARAM})]})
check("a step that SUCCEEDED is never a lesson, warning text and all",
      lessons.mine("geometryAgent", warned) == [], f"{lessons.mine('geometryAgent', warned)}")

done_only = logs({"20260101_000001": [("geometryAgent",
                                       {"status": "done", "summary": "built",
                                        "error": PARAM})],
                  "20260102_000001": [("geometryAgent",
                                       {"status": "done", "summary": "built",
                                        "error": PARAM})]})
check("a finished build is never mined for failures",
      lessons.mine("geometryAgent", done_only) == [])

# The whitelist's actual point: a status this module has never heard of is not
# mined. An exclusion list would read every future status as a failure.
future = logs({"20260101_000001": [("geometryAgent",
                                    {"status": "rolled_back", "error": PARAM})],
               "20260102_000001": [("geometryAgent",
                                    {"status": "rolled_back", "error": PARAM})]})
check("an unrecognised status is not mined",
      lessons.mine("geometryAgent", future) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("scoped to the agent that can act on it")
# ═══════════════════════════════════════════════════════════════════════════
# The rule `_build_outcome_block` already follows: the materials builder is
# never handed the geometry build's revolve errors.

split = logs({"20260101_000001": [("geometryAgent", fail(PARAM)),
                                  ("materialsAgent", fail("RuntimeError: no appearance"))],
              "20260102_000001": [("geometryAgent", fail(PARAM)),
                                  ("materialsAgent", fail("RuntimeError: no appearance"))]})
geo = lessons.mine("geometryAgent", split)
mat = lessons.mine("materialsAgent", split)
check("the geometry builder sees only geometry failures",
      len(geo) == 1 and "param name" in geo[0].example, f"{geo}")
check("the materials builder sees only materials failures",
      len(mat) == 1 and "appearance" in mat[0].example, f"{mat}")
check("asking for no agent in particular sees both",
      len(lessons.mine(None, split)) == 2)

# ═══════════════════════════════════════════════════════════════════════════
section("preflight objections are kept distinct from Fusion's own errors")
# ═══════════════════════════════════════════════════════════════════════════

pre = logs({"20260101_000001": [("geometryAgent",
                                 {"status": "preflight_rejected",
                                  "error": "undefined name `_s`"})],
            "20260102_000001": [("geometryAgent",
                                 {"status": "preflight_rejected",
                                  "error": "undefined name `_s`"})]})
got = lessons.mine("geometryAgent", pre)
check("a repeated preflight objection is a lesson", len(got) == 1)
check("...and is marked as the harness's objection, not Fusion's",
      got and got[0].preflight)
check("a Fusion failure is not marked preflight",
      lessons.mine("geometryAgent", two_runs)[0].preflight is False)
check("the rendered block says which of the two it was",
      "preflight rejected" in lessons.render(got)
      and "Fusion failed" in lessons.render(lessons.mine("geometryAgent", two_runs)))

# ═══════════════════════════════════════════════════════════════════════════
section("bounded, because context economy is the other measured killer")
# ═══════════════════════════════════════════════════════════════════════════

# Each failure appears in a different NUMBER of runs, so the ordering below is
# a real claim. An earlier version gave every lesson the same count, which made
# `sorted(key=-count)` a no-op that any order satisfied — it passed with the
# sort reversed outright.
many: dict[str, list] = {}
for r in range(6):
    run_id = f"2026010{r}_000001"
    many[run_id] = [("geometryAgent",
                     fail(f"RuntimeError: distinct failure number {chr(65 + i)}"))
                    for i in range(30 - r * 4)]
big = logs(many)
mined = lessons.mine("geometryAgent", big)
check("a log full of repeated failures yields many lessons", len(mined) >= 20,
      f"{len(mined)}")
check("the lessons genuinely differ in how often they recurred",
      len({x.count for x in mined}) > 1, f"{sorted({x.count for x in mined})}")
check("the most-repeated lesson comes first",
      [x.count for x in mined] == sorted([x.count for x in mined], reverse=True),
      f"{[x.count for x in mined][:8]}")

rendered = lessons.render(mined)
check("...but the block never carries more than MAX_LESSONS of them",
      rendered.count("\n- ") + int(rendered.startswith("- ")) <= lessons.MAX_LESSONS,
      f"{rendered.count(chr(10) + '- ')}")
check("a hundred runs and four produce a comparably sized block",
      abs(len(rendered) - len(lessons.render(mined[:4]))) < 200)

# The character cap is a SECOND bound, and the entry cap hides it whenever the
# entries are short — which is why this drives four deliberately long ones
# rather than reusing the fixture above. Four lessons under MAX_LESSONS still
# have to be dropped when they do not fit.
long_ones = [lessons.Lesson(signature=f"s{i}", example="E" * 600, runs=["r1", "r2"])
             for i in range(lessons.MAX_LESSONS)]
long_block = lessons.render(long_ones)
check("...and long lessons are dropped to respect the character cap",
      long_block.count("\n- ") + int(long_block.startswith("- "))
      < lessons.MAX_LESSONS, f"{len(long_block)} chars")
check("...leaving the block within its character bound",
      len(long_block) <= lessons.MAX_RENDER_CHARS + 200, f"{len(long_block)}")

# ═══════════════════════════════════════════════════════════════════════════
section("it teaches what the harness already knows, earlier")
# ═══════════════════════════════════════════════════════════════════════════
# The content of a lesson is `explain_fusion_error` — the same push-knowledge
# `_retry_block` delivers today, except today it arrives after the mistake has
# already cost a step at 60-1000 s.

rendered = lessons.render(lessons.mine("geometryAgent", two_runs))
check("the block quotes the real error", "param name is not valid" in rendered)
check("...and carries the harness's explanation of it",
      "ALREADY EXISTS" in rendered or "already exists" in rendered.lower(), rendered)
check("...and names the runs it came from", "20260101_000001" in rendered)
check("...and is worded as history rather than as an instruction",
      "history, not predictions" in rendered)

# An error the harness has no gloss for still renders — the count and the quote
# are the lesson; the explanation is a bonus.
plain = logs({"20260101_000001": [("geometryAgent", fail("RuntimeError: widget askew"))],
              "20260102_000001": [("geometryAgent", fail("RuntimeError: widget askew"))]})
check("an error with no known explanation still renders",
      "widget askew" in lessons.render(lessons.mine("geometryAgent", plain)))

# ═══════════════════════════════════════════════════════════════════════════
section("an enhancement, never a dependency")
# ═══════════════════════════════════════════════════════════════════════════
# self_correction_logs/ is gitignored, so a fresh checkout has NO logs at all.
# That is the ordinary case, not the degraded one.

check("no lessons render as nothing at all", lessons.render([]) == "")
check("a missing log directory is silent",
      lessons.mine("geometryAgent", ROOT_TMP / "does-not-exist") == [])
check("a log directory that is a FILE is silent",
      lessons.mine("geometryAgent", Path(__file__)) == [])

broken = logs({"20260101_000001": [("geometryAgent", fail(PARAM))],
               "20260102_000001": [("geometryAgent", fail(PARAM))]})
(broken / "20260101_000001" / "01_geometryAgent" / "response.json").write_text("not json{")
check("a corrupt response.json costs that step and not the run",
      lessons.mine("geometryAgent", broken) == [])

listy = logs({"20260101_000001": [("geometryAgent", fail(PARAM))]})
(listy / "20260101_000001" / "01_geometryAgent" / "response.json").write_text("[1,2,3]")
check("a response.json that is not an object is skipped",
      lessons.mine("geometryAgent", listy) == [])

stray = logs({"20260101_000001": [("geometryAgent", fail(PARAM))]})
(stray / "20260101_000001" / "notes.txt").write_text("a stray file")
(stray / "loose.txt").write_text("a stray file at the top")
check("stray files in the log tree are ignored",
      lessons.mine("geometryAgent", stray) == [])

old_layout = logs({"20260101_000001": [("geometryAgent", fail(PARAM))],
                   "20260102_000001": [("geometryAgent", fail(PARAM))]})
for run_dir in old_layout.iterdir():
    for step in run_dir.iterdir():
        step.rename(step.with_name("step_01"))
check("a log written by an older layout is skipped, not guessed at",
      lessons.mine("geometryAgent", old_layout) == [])

check("block() is silent with AI_CAD_LESSONS=0",
      block_with("0", two_runs) == "")
check("...and speaks with it left on, so the switch is what silenced it",
      "param name is not valid" in block_with("1", two_runs))


# ═══════════════════════════════════════════════════════════════════════════
section("it actually reaches the builder's prompt")
# ═══════════════════════════════════════════════════════════════════════════
# Every check above passes with `_lessons_block` deleted from `run_builder`.

PROMPTS: list[str] = []


def fake_vision(prompt, image_path=None, text_model=None):
    PROMPTS.append(prompt)
    return '{"thought": "t", "tool": "done", "summary": "done"}'


STATE = {"design_name": "T", "bodies": [], "sketches": [],
         "parameters": [{"name": "wall", "expression": "3.5 mm"}], "timeline": []}

_saved_vision = pipeline.call_vision_model
_saved_log_dir = llm.LOG_DIR
pipeline.call_vision_model = fake_vision
llm.LOG_DIR = two_runs

ctx = pipeline.PipelineContext(brief="a mug")
ctx.requirements = {"part": "mug"}
ctx.plan = {"parameters": [], "steps": ["1. base"], "design_intent": {}}
ctx.state = STATE
ctx.state_text = "Parameters: wall=3.5 mm"

PROMPTS.clear()
pipeline.run_builder("geometryAgent", ctx, "geometry", None, lambda *a: None)
check("the builder was actually driven", len(PROMPTS) == 1, f"{len(PROMPTS)}")
check("the lessons block reaches the real builder prompt",
      PROMPTS and "SEEN IN PREVIOUS RUNS" in PROMPTS[0])
check("...carrying the failure from the logs",
      PROMPTS and "param name is not valid" in PROMPTS[0])
# Placement is load-bearing: durable knowledge belongs with the standing
# instructions, and this run's live material stays nearest the question at the
# end. See TIMELINE_SHOWN's own "lost in the middle" reasoning.
check("...above this run's own material, not buried among it",
      PROMPTS and PROMPTS[0].index("SEEN IN PREVIOUS RUNS")
      < PROMPTS[0].index("ORIGINAL REQUIREMENTS"))

# With no logs, the section must not appear at all. A titled section containing
# nothing reads to an agent as "this system has never failed at anything".
llm.LOG_DIR = ROOT_TMP / "empty-log-dir"
PROMPTS.clear()
pipeline.run_builder("geometryAgent", ctx, "geometry", None, lambda *a: None)
check("with no logs the section is absent entirely",
      PROMPTS and "SEEN IN PREVIOUS RUNS" not in PROMPTS[0])
check("...and the rest of the prompt is unchanged",
      PROMPTS and "ORIGINAL REQUIREMENTS" in PROMPTS[0])

pipeline.call_vision_model = _saved_vision
llm.LOG_DIR = _saved_log_dir
shutil.rmtree(ROOT_TMP, ignore_errors=True)

raise SystemExit(report(min_checks=46))
