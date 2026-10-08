"""Applying the planned material — a name from a list, then one fixed script.

The materials stage used to be an agent. The planner was handed four example
names and told to prefer one that exists in Fusion's library; it chose
"PLA Plastic", which the library does not have. The agent that followed then
guessed the library's name wrong, searched for the missing material, fell back
to ABS on its sixth turn, and went on re-applying the ABS for five more
because the plan still said PLA (20261007_232546: eleven turns, over five
minutes, for a job that is one lookup and one assignment).

So the stage is now two things this module holds apart. The planner picks an
EXACT name from `FUSION_MATERIALS`; and the harness applies it with one fixed
script, falling back to the agent only when that script is refused.

`fusion_material_names.json` is the library as a live Fusion listed it
(324 entries, 323 distinct: the library lists one name twice). The shortlist
is checked against it, because a name that is in the prompt and not in the
library is the original defect.

The generated Fusion script is EXECUTED here against stand-ins for the
material libraries and the bodies — it cannot run for real outside Fusion, and
a script that only parses has proved nothing about finding, assigning and
reading back.
"""

import ast
import json
import types
from pathlib import Path

from _harness import check, report, section

import agents
import pipeline

planning = agents.AGENTS["materialsPlanningAgent"]
LIBRARY = json.loads((Path(__file__).parent / "fusion_material_names.json")
                     .read_text(encoding="utf-8"))

section("the planner is offered only names Fusion holds")
check("the live library fixture is the whole library, not a fragment",
      len(set(LIBRARY)) >= 300, f"{len(set(LIBRARY))} distinct names")
missing = [m for m in planning.FUSION_MATERIALS if m not in LIBRARY]
check("every shortlisted material is in Fusion's library, spelt exactly",
      not missing, f"not in the library: {missing}")
check("  ...and the shortlist is long enough to cover plastics, metals, wood",
      len(planning.FUSION_MATERIALS) >= 40, f"{len(planning.FUSION_MATERIALS)}")
check("  ...with no duplicates",
      len(set(planning.FUSION_MATERIALS)) == len(planning.FUSION_MATERIALS))
check("the library really has no PLA, which is why the planner is told so",
      not any("PLA" in m.split() or m.startswith("PLA ") for m in LIBRARY))

pipeline.backend.is_kernel = lambda: False
fusion_text = pipeline._instructions("materialsPlanningAgent")
check("the Fusion planner is shown every name it may choose",
      all(m in fusion_text for m in planning.FUSION_MATERIALS))
check("  ...and is no longer shown the example that does not exist",
      "PLA Plastic" not in fusion_text and "Glossy (Yellow)" not in fusion_text)
check("  ...and is told what to do for a printed part",
      "no PLA, PETG, TPU or resin" in fusion_text)
check("the kernel planner still gets the kernel's list, not Fusion's",
      "stainless steel" in planning.KERNEL_INSTRUCTIONS
      and "PC/ABS Plastic" not in planning.KERNEL_INSTRUCTIONS)

section("the plan's name is spelt the way the library spells it")
check("a lower-case name is repaired",
      pipeline._canonical_material("abs plastic") == "ABS Plastic")
check("  ...stray spacing too",
      pipeline._canonical_material("  Steel,   Mild ") == "Steel, Mild")
check("a name off the shortlist is passed through, not invented over",
      pipeline._canonical_material("Aluminum 5052") == "Aluminum 5052")

section("the Fusion script finds, assigns and reads back")


class Mat:
    def __init__(self, name):
        self.name = name


class Lib:
    def __init__(self, names):
        self.materials = types.SimpleNamespace(
            itemByName=lambda n: Mat(n) if n in names else None)


class Libs:
    def __init__(self, *libs):
        self.libs = libs
        self.count = len(libs)

    def item(self, i):
        return self.libs[i]


class Body:
    def __init__(self, name, sticks=True):
        self.name, self.entityToken, self.sticks = name, "tok-" + name, sticks
        self._m = None

    @property
    def material(self):
        return self._m

    @material.setter
    def material(self, m):
        self._m = m if self.sticks else None


class Bodies(list):
    count = property(lambda self: len(self))


def run_script(script, names, bodies, occurrences=()):
    out = []
    root = types.SimpleNamespace(
        bRepBodies=bodies,
        allOccurrences=[types.SimpleNamespace(
            component=types.SimpleNamespace(bRepBodies=b)) for b in occurrences])
    env = {"app": types.SimpleNamespace(
               materialLibraries=Libs(Lib({"Other"}), Lib(set(names)))),
           "root": root, "print": lambda *a: out.append(" ".join(map(str, a)))}
    exec(compile(script, "<material>", "exec"), env)
    return out


pipeline.backend.is_kernel = lambda: False
script = pipeline._material_script("ABS Plastic")
check("the script is valid Python", ast.parse(script) is not None)
b1, b2 = Body("Lid"), Body("Base")
shared = Body("Pin")
out = run_script(script, {"ABS Plastic"}, [b1, b2], occurrences=[[shared], [shared]])
check("it finds the name in a LATER library and gives every body the material",
      [b.material.name for b in (b1, b2, shared)] == ["ABS Plastic"] * 3, out)
check("  ...reading each back: one 'Applied' line per body, a shared one once",
      out == ["Applied ABS Plastic to Lid", "Applied ABS Plastic to Base",
              "Applied ABS Plastic to Pin"], out)
for bad, why in (("PLA Plastic", "a material the library lacks"),):
    try:
        run_script(pipeline._material_script(bad), {"ABS Plastic"}, [Body("A")])
        raised = ""
    except RuntimeError as exc:
        raised = str(exc)
    check(f"{why} raises, naming it, rather than printing a success",
          "PLA Plastic" in raised, raised)
try:
    run_script(script, {"ABS Plastic"}, [Body("Ghost", sticks=False)])
    raised = ""
except RuntimeError as exc:
    raised = str(exc)
check("a material that did not take is an error, not an 'Applied'",
      "did not take" in raised, raised)
try:
    run_script(script, {"ABS Plastic"}, [])
    raised = ""
except RuntimeError as exc:
    raised = str(exc)
check("a design with no body is an error", "no body" in raised, raised)
check("a name with a quote in it cannot break out of the script",
      ast.parse(pipeline._material_script('He said "hi"\\')) is not None)

pipeline.backend.is_kernel = lambda: True
check("on the kernel it is the one call the kernel already has",
      pipeline._material_script("PETG") == "ops.set_material(material='PETG')")
pipeline.backend.is_kernel = lambda: False

section("the stage: one script, no agent — and the agent only as a fallback")
events: list[dict] = []
pipeline.set_event_sink(events.append)
logged: list[str] = []
sent: list[str] = []
agent_calls: list[str] = []
fallbacks: list[str] = []


def no_agent(agent, *a, **k):
    agent_calls.append(agent)
    raise AssertionError(f"{agent} was asked to apply a material")


pipeline.get_agent_decision = no_agent
pipeline.build_and_review = lambda name, *a, **k: fallbacks.append(name)


def fusion_ok(script):
    sent.append(script)
    return {"status": "success", "stdout": "Applied ABS Plastic to Block\n",
            "error": None, "render_updated": True, "state": {"bodies": []}}


pipeline.run_script_in_fusion = fusion_ok
ctx = pipeline.PipelineContext(brief="holder")
ctx.materials_plan = {"material": "abs plastic", "process": "3d_print"}
pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
check("one script reached Fusion, with the name repaired", len(sent) == 1
      and "'ABS Plastic'" not in sent[0] and '"ABS Plastic"' in sent[0], sent)
check("  ...no agent was called and no fallback was needed",
      not agent_calls and not fallbacks, (agent_calls, fallbacks))
kinds = [e.get("kind") for e in events]
check("  ...the transcript still shows the script and its result",
      "script" in kinds and "script_result" in kinds, kinds)
check("  ...and the run log keeps the step",
      logged == ["materialsAgent"], logged)

sent.clear(); events.clear(); logged.clear()
pipeline.run_script_in_fusion = lambda s: {
    "status": "failure", "stdout": "", "state": {"bodies": []},
    "error": "no material named 'PLA Plastic' in any Fusion material library"}
ctx.materials_plan = {"material": "PLA Plastic"}
pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
check("a refused name hands the job to the materials agent",
      fallbacks == ["materialsAgent"], fallbacks)
check("  ...after telling the user why",
      any("could not be applied directly" in str(e.get("text", ""))
          for e in events), events)

fallbacks.clear()
pipeline.run_script_in_fusion = lambda s: {"status": "success", "stdout": "",
                                           "state": {"bodies": []}}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("a script that succeeds but prints no read-back is not trusted",
      fallbacks == ["materialsAgent"], fallbacks)

fallbacks.clear()
pipeline.run_script_in_fusion = lambda s: {"status": "success", "stdout": "ok",
                                           "state": {"bodies": []}}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("  ...and neither is output that never says a body was given the material",
      fallbacks == ["materialsAgent"], fallbacks)

fallbacks.clear()
pipeline.backend.is_kernel = lambda: True
pipeline.run_script_in_fusion = lambda s: {"status": "success", "stdout": "PETG",
                                           "state": {"bodies": []}}
ctx.materials_plan = {"material": "PETG"}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("on the kernel a success is the read-back: no fallback",
      fallbacks == [], fallbacks)
pipeline.backend.is_kernel = lambda: False

fallbacks.clear()
ctx.materials_plan = {}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("a plan with no material at all goes to the agent rather than to Fusion",
      fallbacks == ["materialsAgent"], fallbacks)

section("the fallback agent no longer teaches the wrong library name")
materials_text = agents.AGENTS["materialsAgent"].INSTRUCTIONS
check("it does not name 'Fusion 360 Material Library', which Fusion lacks",
      "Fusion 360 Material Library" not in materials_text)
check("  ...it searches every library by index instead",
      "app.materialLibraries.count" in materials_text)
check("  ...and is told an 'Applied' line means finish",
      'HAS verified it: call "done"' in materials_text)

raise SystemExit(report(min_checks=30))
