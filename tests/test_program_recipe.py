"""The whole design as one program: its `P`, its recipe entry, its tools.

Since 2026-11-27 the one agent builds with `program` by default (one FreeCAD
`Part` program that IS the design, `program_recipe.py`), on the research's
finding that a whole-design program did as well as the typed actions at about
half the cost (benchmark/research/REPORT.md). This module covers the parts with no
kernel: reading and rewriting `P`, a rewind that changes a number in it, the
replay hook, and which tools and prompt each authoring mode offers.
`test_kernel_program.py` runs programs on the real kernel.
"""
import os

from _harness import check, report, section

os.environ.pop("AI_CAD_AUTHORING", None)
os.environ.pop("ATHENA_ARM", None)

import athena_mcp  # noqa: E402
import fusion_actions  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import program_recipe as pr  # noqa: E402
import rewind_edit  # noqa: E402

CODE = '''# a hinged box  (café, ±0.1)
P = {
    "length": 80,      # outside, mm
    "wall": 2.0,
    "lift": -1.5,
    "half": 40 / 2,
    "name": "box",
}
base = Part.makeBox(P["length"], 60, 30)
add_body("Base", base)
'''

section("P is read without running anything")
check("literal numbers, in order, signs included; a computed or text entry is left out",
      pr.params(CODE) == {"length": 80.0, "wall": 2.0, "lift": -1.5},
      pr.params(CODE))
check("no P is no numbers", pr.params("add_body('A', Part.makeBox(1, 1, 1))") == {})


def refusal(f, *a):
    try:
        f(*a)
    except pr.ProgramError as exc:
        return str(exc)
    return ""


check("P assigned twice is refused", "twice" in refusal(pr.params, "P = {}\nP = {}\n"))
check("P that is not a dict literal is refused", "dict literal" in refusal(pr.params, "P = dict(a=1)\n"))
check("a program that does not parse says where", "line 1" in refusal(pr.params, "P = {\n"))

section("P is rewritten, and nothing else moves")
new = pr.with_params(CODE, {"length": 100, "wall": 2.5})
check("the named numbers change", pr.params(new) == {"length": 100.0, "wall": 2.5, "lift": -1.5},
      pr.params(new))
check("every other character is as it was (comments, spacing, the non-ASCII line)",
      new == CODE.replace('"length": 80,', '"length": 100,').replace('"wall": 2.0,', '"wall": 2.5,'),
      new)
check("a whole number is written without a decimal point",
      '"length": 100,' in new)
check("a negative number can be set", pr.params(pr.with_params(CODE, {"lift": -3}))["lift"] == -3.0)
check("a name P does not state is refused, naming what it has",
      "length, wall, lift" in refusal(pr.with_params, CODE, {"height": 5}))
check("a value that is not a number is refused", "number" in refusal(pr.with_params, CODE, {"wall": "3"}))
check("a program with no P cannot be set without a model",
      "no `P`" in refusal(pr.with_params, "x = 1\n", {"a": 1}))

section("the recipe entry")
entry = {"seq": 0, "action": pr.ACTION, "args": {"code": CODE}, "plan_step": 1}
check("is_program and states", pr.is_program(entry) and pr.states(entry, "wall")
      and not pr.states(entry, "half") and not pr.states({"action": "hole"}, "wall"))
check("the kernel script carries the code as one literal",
      pr.script(CODE) == f"program_run({CODE!r})")
check("the fast path finds the program entry as the one reading the parameter",
      pipeline._reads_parameter(entry, "wall") and not pipeline._reads_parameter(entry, "nope"))

section("a rewind changes a number in P with no model")
plan = {"steps": ["[program] the box"], "parameters": []}
done = rewind_edit.apply([entry], plan, [{"change": "number", "parameter": "wall", "to": 3}])
check("it is accepted", not isinstance(done, str), done)
if not isinstance(done, str):
    check("  ...and the entry's code says wall 3",
          pr.params(done.recipe[0]["args"]["code"])["wall"] == 3.0, done.recipe[0])
    check("  ...the rest of the program untouched",
          done.recipe[0]["args"]["code"] == CODE.replace('"wall": 2.0,', '"wall": 3,'))
    check("  ...and it says so in words", any("wall -> 3 mm" in ln for ln in done.lines), done.lines)
bad = rewind_edit.apply([entry], plan, [{"change": "number", "entry": 1, "slot": "length_mm", "to": 5}])
check("a slot change on a program is refused with what to do instead",
      isinstance(bad, str) and "[program]" in bad and "parameter" in bad, bad)
bad = rewind_edit.apply([entry], plan, [{"change": "number", "parameter": "height", "to": 5}])
check("a number P does not state is refused", isinstance(bad, str), bad)

section("library parts are resolved before the program runs")
LIB = 'sg = library_part("towerpro-sg90")\nb = library_part("bearing-608")\nsg2 = library_part("towerpro-sg90")\n'
check("each part the program names, once", pr.library_calls(LIB) == [("towerpro-sg90", None), ("bearing-608", None)],
      pr.library_calls(LIB))
specs = pr.resolve_parts(LIB)
check("resolved into numbers the kernel builds from (steps and interfaces)",
      set(specs) == {"towerpro-sg90", "bearing-608"}
      and specs["towerpro-sg90"]["steps"] and any(i["name"] == "shaft" for i in specs["towerpro-sg90"]["interfaces"]))
check("the kernel script carries them", "parts=" in pr.script_for(LIB) and pr.script_for("x = 1\n") == pr.script("x = 1\n"))
check("a computed id or length is left to `run`, not refused (5 of 39 exp5 program calls were)",
      pr.library_calls("n = 'a'\nlibrary_part(n)\nlibrary_part('x', length_mm=L)\n") == [])

section("parts the program computes are resolved when the kernel reaches them")
# `round(...)` is not read off the text (`guessed_refs`), so the kernel has to ask
COMPUTED = 'P = {"screw": 12}\ns = library_part("iso-4762-m3", length_mm=round(P["screw"]))\n'
calls = []
pr._NEEDED_BEFORE.clear()


def kernel_like(script):
    """Fails the way `program._library` does until the script carries the part."""
    calls.append(script)
    if "iso-4762-m3@12" in script:
        return {"status": "success", "error": None}
    return {"status": "failure", "error": 'ProgramError: library part needed: ["iso-4762-m3", 12.0]'}


got = pr.run(COMPUTED, kernel_like)
check("the program runs: the kernel named the part, the harness resolved it, the program ran again",
      got["status"] == "success" and len(calls) == 2 and "iso-4762-m3@12" in calls[1], calls)
check("guessed_refs reads a computed length off the text: P, a helper's parameter at its "
      "call sites, a constant, a for over literals, arithmetic",
      pr.guessed_refs('P = {"s": 12}\nlibrary_part("iso-4762-m3", length_mm=P["s"])\n')
      == [("iso-4762-m3", 12.0)]
      and pr.guessed_refs('def screw(n, L):\n    library_part("iso-4762-m2", length_mm=L)\n'
                          'screw("a", 8)\nscrew("b", 5)\n') == [("iso-4762-m2", 5.0), ("iso-4762-m2", 8.0)]
      and pr.guessed_refs('SL = 6\nfor k in (1, 2):\n    library_part("iso-4762-m2", length_mm=SL + k)\n')
      == [("iso-4762-m2", 7.0), ("iso-4762-m2", 8.0)]
      and pr.guessed_refs('size = "m3"\nlibrary_part("iso-4762-" + size, length_mm=8)\n')
      == [("iso-4762-m3", 8.0)],
      pr.guessed_refs('def screw(n, L):\n    library_part("iso-4762-m2", length_mm=L)\n'
                      'screw("a", 8)\nscrew("b", 5)\n'))
check("  ...and nothing for a program with a `try` (it could catch the kernel's request)",
      pr.guessed_refs('P = {"s": 12}\ntry:\n    library_part("iso-4762-m3", length_mm=P["s"])\n'
                      'except Exception:\n    pass\n') == [])
once = []
GUESSABLE = 'P = {"screw": 12}\ns = library_part("iso-4762-m3", length_mm=P["screw"])\n'
got = pr.run(GUESSABLE, lambda s: (once.append(s), kernel_like(s))[1])
check("a part the text gives is resolved before the run: one run, the guess named with its "
      "exact length", got["status"] == "success" and len(once) == 1
      and "guessed={'iso-4762-m3@12': 12.0}" in once[0], once)
again = []
pr.run(COMPUTED, lambda s: (again.append(s), kernel_like(s))[1])
check("a part a run of this process needed is remembered: the next build runs once",
      len(again) == 1, len(again))
check("a build draws no picture unless AI_CAD_BUILD_RENDER=1",
      type(pr._no_build_render()).__name__ == "no_render")
check("needed() reads the part from the kernel's error",
      pr.needed({"status": "failure", "error": 'x library part needed: ["a", null] y'}) == ("a", None))
check("  ...and nothing from a success or another error",
      pr.needed({"status": "success"}) is None and pr.needed({"status": "failure", "error": "boom"}) is None)
check("a computed id the library does not have is refused, pointing at `part`",
      "`part`" in refusal(pr.run, "library_part(n)\n",
                          lambda s: {"status": "failure", "error": 'library part needed: ["no-such", null]'}))
asked = []
pr._NEEDED_BEFORE.clear()
endless = pr.run("x\n", lambda s: (asked.append(s), {"status": "failure", "error":
                 f'library part needed: ["iso-4762-m3", {len(asked) + 1}]'})[1])
check("a program that keeps asking for new parts stops after MAX_PASSES runs",
      len(asked) == pr.MAX_PASSES and endless["status"] == "failure", len(asked))
literal = []
pr.run('library_part("iso-4762-m3", length_mm=8)\n', lambda s: (literal.append(s), {"status": "success"})[1])
check("a program with literal parts runs once, as before", len(literal) == 1 and "iso-4762-m3@8" in literal[0])
check("a part the library does not have is refused, pointing at `part`",
      "`part`" in refusal(pr.resolve_parts, "library_part('no-such-part')\n"))
check("a part with no solid says so", "no solid" in refusal(pr.resolve_parts, "library_part('sg90-horn-set')\n"),
      refusal(pr.resolve_parts, "library_part('sg90-horn-set')\n"))

section("the authoring modes")
os.environ.pop(one_agent.AUTHORING_ENV, None)
names = [t["name"] for t in one_agent.tools()]
check("program is the default", one_agent.authoring() == "program")
check("program mode offers `program`, no `script` and no catalog action",
      "program" in names and "script" not in names
      and not ({a.id for a in fusion_actions.available()} & set(names)), names)
check("  ...and keeps the harness tools",
      {"state", "measure", "simulate", "look", "accept", "check", "rewind", "done"} <= set(names))
spec = one_agent.program_tool()
check("the program tool names the finishing helpers and P",
      all(w in spec["description"] for w in ("round_edges", "boss", "rib", "counterbore", "P = {")))
prompt = one_agent.system_text()
check("the program prompt says to build with `program` and asks for more than the minimum, "
      "listing no features",
      "Build with `program`" in prompt and "not the minimum that passes" in prompt
      and "bearing seats" not in prompt
      and "Build with the action tools" not in prompt and "`script` runs" not in prompt)
os.environ[one_agent.AUTHORING_ENV] = "actions"
names = [t["name"] for t in one_agent.tools()]
check("actions mode is exactly the list before (catalog and script, no program)",
      "script" in names and "program" not in names
      and {a.id for a in fusion_actions.available()} <= set(names))
check("  ...and the prompt before", one_agent.system_text() == one_agent.SYSTEM)
os.environ[one_agent.AUTHORING_ENV] = "nonsense"
check("an unknown mode is the default, not an error", one_agent.authoring() == "program")
os.environ.pop(one_agent.AUTHORING_ENV, None)

section("the MCP server")
mcp = [t["name"] for t in athena_mcp.mcp_tools()]
check("the product server offers `program`", "program" in mcp and "script" not in mcp, mcp)
text = athena_mcp.instructions()
check("its instructions say a design is a file to `build` (the program tool writes it) and fit the cap",
      "`build`" in text and "FreeCAD Part program" in text and len(text) <= athena_mcp.MCP_LIMIT, len(text))
os.environ["ATHENA_ARM"] = "typed"
arm = [t["name"] for t in athena_mcp.mcp_tools()]
check("a research arm still gets the typed list it was measured with",
      "extrude_rectangle" in arm and "program" not in arm, arm[:12])
os.environ.pop("ATHENA_ARM", None)

raise SystemExit(report(min_checks=49))
