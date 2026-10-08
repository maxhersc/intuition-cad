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
        ordered = sorted(names)
        self.materials = types.SimpleNamespace(
            itemByName=lambda n: Mat(n) if n in names else None,
            count=len(ordered), item=lambda j: Mat(ordered[j]))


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
# The script falls back to the library's NEAREST name, and says so — the one
# judgement the retired second agent used to make. Cutoff 0.9: close enough to
# be a spelling or a plural, never a different material (PC/ABS is not ABS).
out = run_script(pipeline._material_script("ABS Plastics"), {"ABS Plastic"},
                 [Body("A")])
check("a name one letter off uses the nearest library name and says so",
      out[0].startswith("NOTE:") and "'ABS Plastic'" in out[0]
      and out[-1] == "Applied ABS Plastic to A", out)
try:
    run_script(pipeline._material_script("PC/ABS Plastic"), {"ABS Plastic"},
               [Body("A")])
    raised = ""
except RuntimeError as exc:
    raised = str(exc)
check("a DIFFERENT material is never swapped in for the one asked for",
      "PC/ABS Plastic" in raised, raised)
check("a name with a quote in it cannot break out of the script",
      ast.parse(pipeline._material_script('He said "hi"\\')) is not None)

pipeline.backend.is_kernel = lambda: True
check("on the kernel it is the one call the kernel already has",
      pipeline._material_script("PETG") == "ops.set_material(material='PETG')")
pipeline.backend.is_kernel = lambda: False

section("the stage: one script, no agent — and no second agent behind it")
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


def fusion_ok(script):
    sent.append(script)
    return {"status": "success", "stdout": "Applied ABS Plastic to Block\n",
            "error": None, "render_updated": True, "state": {"bodies": []}}


def notes():
    return " | ".join(str(e.get("text", "")) for e in events
                      if e.get("kind") == "note")


pipeline.run_script_in_fusion = fusion_ok
ctx = pipeline.PipelineContext(brief="holder")
ctx.materials_plan = {"material": "abs plastic", "process": "3d_print"}
pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
check("one script reached Fusion, with the name repaired", len(sent) == 1
      and "'ABS Plastic'" not in sent[0] and '"ABS Plastic"' in sent[0], sent)
check("  ...no agent was called and no review loop was started",
      not agent_calls and not builds, (agent_calls, builds))
kinds = [e.get("kind") for e in events]
check("  ...the transcript still shows the script and its result",
      "script" in kinds and "script_result" in kinds, kinds)
check("  ...and the run log keeps the step under the one materials agent",
      logged == ["materialsPlanningAgent"], logged)

# Each of these used to hand the job to a second agent and a review loop. A
# material is never worth that: the design keeps what it has and the user is told.
for label, reply in (
        ("a refused name",
         {"status": "failure", "stdout": "", "state": {"bodies": []},
          "error": "no material named 'PLA Plastic' in any Fusion material library"}),
        ("a script that succeeds but prints no read-back",
         {"status": "success", "stdout": "", "state": {"bodies": []}}),
        ("output that never says a body was given the material",
         {"status": "success", "stdout": "ok", "state": {"bodies": []}})):
    events.clear(); builds.clear(); logged.clear()
    pipeline.run_script_in_fusion = lambda s, _r=reply: _r
    ctx.materials_plan = {"material": "PLA Plastic"}
    pipeline.stage_materials(ctx, lambda agent, *a: logged.append(agent))
    check(f"{label} starts no second agent and no review loop",
          not builds and not agent_calls, (builds, agent_calls))
    check(f"  ...tells the user the design keeps its material ({label})",
          "keeps the material it has" in notes(), notes())
    check(f"  ...and still logs the attempt ({label})",
          logged == ["materialsPlanningAgent"], logged)

builds.clear(); events.clear()
pipeline.backend.is_kernel = lambda: True
pipeline.run_script_in_fusion = lambda s: {"status": "success", "stdout": "PETG",
                                           "state": {"bodies": []}}
ctx.materials_plan = {"material": "PETG"}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("on the kernel a success is the read-back: nothing else happens",
      not builds and "keeps the material" not in notes(), (builds, notes()))
pipeline.backend.is_kernel = lambda: False

builds.clear(); events.clear(); sent.clear()
pipeline.run_script_in_fusion = fusion_ok
ctx.materials_plan = {}
pipeline.stage_materials(ctx, lambda agent, *a: None)
check("a plan with no material sends nothing to Fusion and starts no agent",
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
      "only materials agent" in agents.AGENTS["materialsPlanningAgent"].INSTRUCTIONS
      and "fixed script" in agents.AGENTS["materialsPlanningAgent"].INSTRUCTIONS)
check("the fixed script searches every library by index (the retired agent "
      "taught a library name Fusion lacks)",
      "app.materialLibraries.count" in pipeline._material_script("ABS Plastic")
      and "Fusion 360 Material Library" not in pipeline._material_script("ABS Plastic"))

raise SystemExit(report(min_checks=30))
