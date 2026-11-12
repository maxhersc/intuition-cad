"""Applying the planned material — a name from a list, then one fixed call.

The materials stage used to be an agent. The planner was handed four example
names and told to prefer one that exists in Fusion's library; it chose
"PLA Plastic", which the library did not have, and the agent that followed
spent eleven turns, over five minutes, on a job that is one lookup and one
assignment (20261007_232546).

So the stage is two things this module holds apart. The planner picks a name
from `KERNEL_MATERIALS`, the names the kernel's `ops.set_material` knows; and
the harness applies it with ONE fixed call, with no agent behind it. Fusion,
and the Fusion library this module once checked the shortlist against, were
removed on 2026-11-11 (CAD_BACKEND.md section 11); `test_kernel_pipeline`
holds every name in the list to one the real kernel accepts.
"""

from _harness import check, report, section

import agents
import pipeline

planning = agents.AGENTS["materialsPlanningAgent"]

section("the planner is offered only names the kernel knows")
text = pipeline._instructions("materialsPlanningAgent")
check("the planner is shown every name it may choose",
      all(m in text for m in planning.KERNEL_MATERIALS))
check("  ...with no duplicates",
      len(set(planning.KERNEL_MATERIALS)) == len(planning.KERNEL_MATERIALS))
check("  ...and none of Fusion's library names or its example",
      "PC/ABS Plastic" not in text and "Glossy (Yellow)" not in text
      and "Fusion" not in text, text[-400:])
check("printed plastics are offered by the name a person uses",
      all(m in planning.KERNEL_MATERIALS for m in ("PLA", "PETG", "TPU")))
check("the old name for the kernel's instructions is the same text",
      planning.KERNEL_INSTRUCTIONS is planning.INSTRUCTIONS)

section("the plan's name is spelt the way the list spells it")
check("a different case is repaired",
      pipeline._canonical_material("petg") == "PETG")
check("  ...stray spacing too",
      pipeline._canonical_material("  stainless   steel ") == "stainless steel")
check("a name off the list is passed through, not invented over",
      pipeline._canonical_material("Aluminum 5052") == "Aluminum 5052")

section("the call is the one operation the kernel has")
check("it is ONE call naming the material",
      pipeline._material_script("PETG") == "ops.set_material(material='PETG')")
check("a name with a quote in it cannot break out of the call",
      pipeline._material_script('He said "hi\'') .startswith("ops.set_material(")
      and compile(pipeline._material_script('He said "hi\''), "<m>", "exec"))

section("the stage: one call, no agent — and no second agent behind it")
events: list[dict] = []
pipeline.set_event_sink(events.append)
logged: list[str] = []
sent: list[str] = []
agent_calls: list[str] = []
builds: list[str] = []


def no_agent(agent, *a, **k):
    agent_calls.append(agent)
    raise AssertionError(f"{agent} was asked to apply a material")


pipeline.get_agent_decision = no_agent
pipeline.build_and_review = lambda name, *a, **k: builds.append(name)


def kernel_ok(script):
    sent.append(script)
    return {"status": "success", "stdout": "Block: PETG (petg, 1.27 g/cm3)\n",
            "error": None, "render_updated": True, "state": {"bodies": []}}


def notes():
    return " | ".join(str(e.get("text", "")) for e in events
                      if e.get("kind") == "note")


pipeline.run_script_in_fusion = kernel_ok
ctx = pipeline.PipelineContext(brief="holder")
ctx.materials_plan = {"material": "petg", "process": "3d_print"}
pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
check("one call reached the CAD, with the name repaired",
      sent == ["ops.set_material(material='PETG')"], sent)
check("  ...no agent was called and no review loop was started",
      not agent_calls and not builds, (agent_calls, builds))
kinds = [e.get("kind") for e in events]
check("  ...the transcript still shows the call and its result",
      "script" in kinds and "script_result" in kinds, kinds)
check("  ...a success is the read-back: the kernel raises when it did not take",
      "keeps the material" not in notes(), notes())
check("  ...and the run log keeps the step under the one materials agent",
      logged == ["materialsPlanningAgent"], logged)

# A refusal used to hand the job to a second agent and a review loop. A
# material is never worth that: the design keeps what it has and the user is told.
events.clear(); builds.clear(); logged.clear()
pipeline.run_script_in_fusion = lambda s: {
    "status": "failure", "stdout": "", "state": {"bodies": []},
    "error": "KernelError: no material matches 'unobtainium'"}
ctx.materials_plan = {"material": "unobtainium"}
pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
check("a refused name starts no second agent and no review loop",
      not builds and not agent_calls, (builds, agent_calls))
check("  ...tells the user the design keeps its material",
      "keeps the material it has" in notes(), notes())
check("  ...and still logs the attempt", logged == ["materialsPlanningAgent"],
      logged)

builds.clear(); events.clear(); sent.clear()
pipeline.run_script_in_fusion = kernel_ok
ctx.materials_plan = {}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("a plan with no material sends nothing and starts no agent",
      not builds and not sent and not agent_calls, (builds, sent))
check("  ...and says the design keeps its default", "default" in notes(), notes())

section("there is ONE materials agent")
check("materialsAgent is not in the registry",
      "materialsAgent" not in agents.AGENTS)
check("  ...nor in the tool table, the builder routing or the instructions",
      "materialsAgent" not in pipeline.AGENT_TOOL_SPECS
      and "materialsAgent" not in pipeline.BUILDER_AGENTS
      and "materialsAgent" not in agents.INSTRUCTIONS)
check("the planner is the one agent that mentions materials in the registry",
      [n for n in agents.AGENTS if "aterial" in n] == ["materialsPlanningAgent"],
      [n for n in agents.AGENTS if "aterial" in n])
check("the planner is told it is the only one, and that a script applies it",
      "only materials agent" in planning.INSTRUCTIONS
      and "fixed script" in planning.INSTRUCTIONS)

raise SystemExit(report(min_checks=22))
