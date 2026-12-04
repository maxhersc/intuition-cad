"""What `check` measures unasked, on the real kernel (`design_checks.measured_facts`
with `llm.measure`), against shapes whose answers are known by hand:

    a 20 mm cube sunk 2 mm into a plate          share 20 x 20 x 2 = 800 mm3,
                                                 near the middle of the overlap
    a cup with a 0.6 mm floor and 3 mm walls     its thinnest wall 0.6 mm
    a library M3 screwed into the plate          counted apart: no thread is
                                                 modelled, so it overlaps its hole
    a bought stand-in                            not measured, named as bought

and the one agent's `check` answer carries those lines, measured once per
design (a second `check` on the same design asks the kernel nothing more).
SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)
os.environ["AI_CAD_FACTS"] = "1"

import design_checks  # noqa: E402
import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-facts-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL

DESIGN = '''
add_body("Plate", Part.makeBox(60, 40, 10))
add_body("Cube", Part.makeBox(20, 20, 20, V(5, 5, 8)))
cup = Part.makeBox(30, 30, 20, V(0, 50, 0)).cut(Part.makeBox(24, 24, 20, V(3, 53, 0.6)))
add_body("Cup", cup)
add_body("Servo", Part.makeBox(23, 12.2, 29, V(40, 100, 0)), kind="bought")
add_body("Screw", library_part("iso-4762-m3", length_mm=10).at((45, 30, 10)))
'''

r = llm.run_script_in_fusion(pr.script_for(DESIGN))
check("the design builds", r.get("status") == "success", (r.get("error") or "")[-600:])
state = llm.get_fusion_state()["state"]

# ═════════════════════════════════════════════════════════════════════════════
section("The facts, measured")

lines = design_checks.measured_facts(state, llm.measure)
text = "\n".join(lines)
print("\n".join(lines))
check("two lines: shared volume, then walls", len(lines) == 2, lines)
check("the cube sunk 2 mm into the plate shares 800 mm3, named with where",
      "Plate and Cube 800.0 mm3 near (15, 15, 9)" in text
      or "Cube and Plate 800.0 mm3 near (15, 15, 9)" in text, text)
check("the library screw's overlap with the plate is counted apart, not listed",
      "Screw" not in lines[0].split("(")[0] and "1 library fastener" in lines[0], lines[0])
check("the cup's 0.6 mm floor is its thinnest wall, with where",
      "Cup 0.60 mm at" in lines[1], lines[1])
check("the bought stand-in is not measured and is named as bought",
      "Servo (bought)" in lines[1], lines[1])

# ═════════════════════════════════════════════════════════════════════════════
section("The one agent's `check` says them, once per design")

import one_agent  # noqa: E402


class Ctx:
    def __init__(self):
        self.state = llm.get_fusion_state()["state"]

    def refresh_state(self):
        self.state = llm.get_fusion_state()["state"]


run = one_agent._Run.__new__(one_agent._Run)
run.ctx, run.items, run._kept = Ctx(), [], {}
run.reused_items = run.measured_items = 0
asked = []
real = one_agent._measure
one_agent._measure = lambda q, **a: (asked.append(q), real(q, **a))[1]
out, err = run.check({})
check("`check` answers with the facts under their own heading",
      not err and "MEASURED WITHOUT BEING ASKED" in out and "800.0 mm3" in out
      and "Cup 0.60 mm" in out, out[-1500:])
first = list(asked)
out2, _ = run.check({})
check("a second `check` on the same design measures nothing again and says the same",
      asked == first and "800.0 mm3" in out2, (asked, first))
os.environ["AI_CAD_FACTS"] = "0"
out3, _ = run.check({})
check("AI_CAD_FACTS=0: no facts block", "MEASURED WITHOUT BEING ASKED" not in out3)
one_agent._measure = real

KERNEL.stop()
raise SystemExit(report(min_checks=8))
