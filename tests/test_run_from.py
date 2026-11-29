"""`run_from`: the two recipe changes a session can start, and nothing else.

The ten-agent pipeline's stage entries (requirements, plan, geometry, review,
materials, amend, research) were removed with it (PIPELINE_REMOVAL.md); what
is left is `rewind` (numbers, additions and removals on the recipe, replayed
with no model) and `undo`. The kernel side of both is driven in
`test_rewind`, `test_edit_decisions` and `test_kernel_face_edit`; here are the
refusals, which run nothing:

  * an entry of the removed pipeline is refused in words that say so;
  * a rewind needs an instruction, a design to change and changes that apply;
  * an undo needs a change to undo, on this design's document;
  * a refused entry raises `EntryRefused`, having created no run directory and
    sent nothing to the CAD.
"""

from pathlib import Path

from _harness import check, report, section

import llm
import pipeline
import session as S

LOGS = Path(llm.LOG_DIR)
STATE = {"design_name": "T", "bodies": [{"name": "Plate", "volume_cm3": 9.6}],
         "sketches": [], "parameters": [], "timeline": [{"index": 0, "name": "E"}]}
PLAN = {"design_intent": {}, "parameters": [],
        "steps": ["1. [extrude_rectangle] 'Plate' 60 x 40 x 4"]}
RECIPE = [{"seq": 0, "plan_step": 1, "action": "extrude_rectangle",
           "args": {"body_name": "Plate", "length_mm": 60, "width_mm": 40, "height_mm": 4},
           "timeline_before": 0, "params_before": []}]
SCRIPTS: list[str] = []


def run_dirs():
    return sorted(LOGS.glob("*")) if LOGS.exists() else []


pipeline.ensure_fusion_ready = lambda: None
pipeline.run_script_in_fusion = lambda script: SCRIPTS.append(script) or {
    "status": "success", "state": STATE}

built = S.DesignSession(id="b", brief="a plate", plan=PLAN, recipe=RECIPE,
                        ended="completed", snapshot=S.snapshot(STATE), sync=S.MATCH)
empty = S.DesignSession(id="e")
R = pipeline.entry_refusal

section("the entries are the recipe's, and the pipeline's are said to be gone")
check("rewind and undo are the only entries", pipeline.ENTRIES == ("rewind", "undo"))
for start in ("requirements", "plan", "geometry", "review", "materials", "amend", "research"):
    check(f"`{start}` is refused, saying the pipeline's stages were removed",
          "removed" in R(built, start) and start in R(built, start), R(built, start))

section("rewind: an instruction, a design to change, and changes that apply")
check("a rewind needs an instruction", "instruction" in R(built, "rewind"))
check("  ...and a design with a plan and a recipe",
      "no plan" in R(empty, "rewind", "thicker", changes=[]))
check("a change that cannot apply is refused with the reason, before anything runs",
      "entry 9" in R(built, "rewind", "wider",
                     changes=[{"change": "number", "entry": 9, "slot": "length_mm", "to": 5}]))
check("  ...and one that applies is not",
      R(built, "rewind", "wider",
        changes=[{"change": "number", "entry": 1, "slot": "length_mm", "to": 70}]) == "")
other = S.DesignSession(**{**built.to_dict(), "sync": S.FOREIGN, "sync_detail": "elsewhere"})
check("a rewind on a document that is not this design's last build is refused",
      "not this design" in R(other, "rewind", "wider",
                             changes=[{"change": "number", "entry": 1,
                                       "slot": "length_mm", "to": 70}]))

section("undo: a change to undo, on this design's document")
check("with no earlier version there is nothing to undo", "no change to undo" in R(built, "undo"))
earlier = S.DesignSession(**{**built.to_dict(), "previous": {"plan": PLAN, "recipe": RECIPE}})
check("  ...and with one, undo can start", R(earlier, "undo") == "")

section("a refused entry runs nothing at all")
before = run_dirs()
try:
    pipeline.run_from(S.DesignSession(id="nothing"), "geometry", "thicker")
    check("the refusal raised", False)
except pipeline.EntryRefused as exc:
    check("it raises EntryRefused naming why", "removed" in str(exc), str(exc))
check("  no run directory was created", run_dirs() == before)
check("  no script reached the CAD", not SCRIPTS)
check("EntryRefused is a PipelineError, so front ends already handle it",
      issubclass(pipeline.EntryRefused, pipeline.PipelineError))

# The module's 70 checks were of the pipeline's stage entries, deleted with
# them (PIPELINE_REMOVAL.md); these are the two entries left.
raise SystemExit(report(min_checks=19))
