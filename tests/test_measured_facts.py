"""What `check` measures without being asked (`design_checks.measured_facts`).

The diagnosis of 2026-12-04 (`/Users/Shared/athena-bench/quality/DIAGNOSIS.md`)
counted 121 scorer failures over 98 runs; the largest group (35) were faults the
kernel measures in one call and the model never asked about: a 0.40 mm floor
under a screw in a horn hub (`exp7/arm-payload r4`), 0.65 mm under lid screws
(`wording/before r2`), a servo sunk 14.5 mm3 into its pocket, an output shaft
sunk 143.8 mm3 into a floor boss (`exp7/gearbox r4`). `check` reported none of
them: its findings were "a body in pieces" and a bought part's drift.

So `check` now says, as facts and with no threshold and no verdict, every pair
of bodies that share volume as built and the thinnest wall of each made body,
each with where. No model, no kernel here: `measure` is a fake that answers
in the shape the kernel's `interference` and `wall_thickness` do, and what is
checked is the text the harness builds from it. The decisions:

* No threshold: nothing is called thin or too much; the numbers are said.
* A library fastener's overlap with what it screws into is said apart, as a
  count: no thread is modelled, so every screw "overlaps" its hole.
* Where: every line names the place in mm, so the model can find it.
* A measurement that cannot be made is said so, never silence and never an
  exception (D0: a check that could not run is not one that passed).
* The walls are a SAMPLE and the line says what that means.
* Nothing is a gate: the facts are information in `check`'s answer only.

Every check was broken on purpose (the formatter returning [] / dropping the
fastener filter / dropping the place); each one failed.
"""
import os

from _harness import check, report, section

import design_checks as D

STATE = {"bodies": [
    {"name": "Base", "kind": "made"},
    {"name": "OutShaft", "kind": "made"},
    {"name": "Hub", "kind": "made"},
    {"name": "Servo1", "kind": "bought"},
    {"name": "Screw0", "kind": "hardware", "library": {"id": "iso-4762-m3"}},
]}

INTERFERENCE = {"pairs": [
    {"a": "Base", "b": "OutShaft", "volume_mm3": 143.846, "centroid_mm": [72.4, 0.0, 4.1],
     "a_component": "Housing", "b_component": "Output"},
    {"a": "Base", "b": "Screw0", "volume_mm3": 10.799, "centroid_mm": [-8.0, -26.0, 21.5],
     "a_component": "Housing", "b_component": "Housing"},
    {"a": "Base", "b": "Servo1", "volume_mm3": 14.527, "centroid_mm": [0.0, 0.0, 20.0],
     "a_component": "Housing", "b_component": "Housing"},
], "interfering": True}

WALLS = {"bodies": [
    {"body": "Base", "min_mm": 2.4, "at_mm": [-5.6, -15.68, 4.32], "complete": True},
    {"body": "Hub", "min_mm": 0.4, "at_mm": [-1.6, 0.0, 36.6], "complete": True},
    {"body": "OutShaft", "min_mm": None, "at_mm": None, "complete": False},
], "cut_short": ["OutShaft"], "skipped_library": ["Screw0"],
    "skipped_kind": [{"body": "Screw0", "kind": "hardware"}, {"body": "Servo1", "kind": "bought"}]}


class Measure:
    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def __call__(self, query, **args):
        self.calls.append((query, args))
        got = self.answers[query]
        if isinstance(got, Exception):
            raise got
        return got


# ═════════════════════════════════════════════════════════════════════════════
section("Shared volume as built")

m = Measure(interference=INTERFERENCE, wall_thickness=WALLS)
lines = D.measured_facts(STATE, m)
text = "\n".join(lines)
check("both measurements are asked, of the whole design",
      [q for q, _ in m.calls] == ["interference", "wall_thickness"]
      and all(a == {} for _, a in m.calls), m.calls)
check("a pair of bodies sharing volume is named with how much and where",
      "Base and OutShaft" in text and "143.8 mm3" in text and "(72.4, 0, 4.1)" in text, text)
check("... with the parts each is in, when they differ",
      "Housing" in text and "Output" in text, text)
check("a bought stand-in sunk in its pocket is a fact like any other",
      "Base and Servo1" in text and "14.5 mm3" in text, text)
check("a library fastener's overlap is not listed as a pair: it is counted apart, "
      "because no thread is modelled",
      "Base and Screw0" not in text and "1 library fastener" in text and "thread" in text, text)
check("the largest overlap comes first",
      text.find("Base and OutShaft") < text.find("Base and Servo1"), text)

clean = D.measured_facts(STATE, Measure(interference={"pairs": [], "interfering": False},
                                        wall_thickness=WALLS))
check("no shared volume is said as a fact too",
      any("No two bodies share volume" in ln for ln in clean), clean)

# ═════════════════════════════════════════════════════════════════════════════
section("The thinnest wall of each made body")

check("each made body's thinnest wall is said with where it is, thinnest first",
      "Hub 0.40 mm at (-1.6, 0, 36.6)" in text and "Base 2.40 mm" in text
      and text.find("Hub 0.40") < text.find("Base 2.40"), text)
check("no threshold: nothing is called thin, too thin or failing",
      not any(w in text.lower() for w in ("too thin", "fail", "should", "must", "minimum")), text)
check("the line says the walls are a sample (it can read thicker, never thinner)",
      "sampled" in text and "thicker" in text, text)
check("a body the time limit did not reach is named as not reached",
      "OutShaft" in text.split("wall")[-1] and "time limit" in text, text)
check("bodies passed over for what they are (bought, hardware) are named as not measured",
      "Servo1" in text and "bought" in text, text)

many = {"bodies": [{"body": f"B{i}", "min_mm": 1.0 + i, "at_mm": [i, 0, 0],
                    "complete": True} for i in range(12)]}
long = "\n".join(D.measured_facts(STATE, Measure(
    interference={"pairs": [], "interfering": False}, wall_thickness=many)))
check("many bodies: the thinnest are listed and the rest counted with the least of them",
      "B0 1.00 mm" in long and "B11" not in long and "more" in long, long)

one = {"body": "Hub", "min_mm": 0.4, "at_mm": [-1.6, 0.0, 36.6], "complete": True}
check("a design of one body (the kernel's single-body answer shape) is read the same",
      "Hub 0.40 mm" in "\n".join(D.measured_facts(STATE, Measure(
          interference={"pairs": []}, wall_thickness=one))))

# ═════════════════════════════════════════════════════════════════════════════
section("A measurement that cannot be made")

broke = D.measured_facts(STATE, Measure(interference=RuntimeError("kernel gone"),
                                        wall_thickness=RuntimeError("kernel gone")))
check("is said NOT MEASURED with the reason, and never raises",
      len(broke) == 2 and all("NOT MEASURED" in ln and "kernel gone" in ln for ln in broke),
      broke)
check("an empty design asks nothing and says nothing",
      D.measured_facts({"bodies": []}, Measure()) == [])

# ═════════════════════════════════════════════════════════════════════════════
section("The switch")

saved = {k: os.environ.get(k) for k in ("AI_CAD_FACTS", "ATHENA_ARM")}
os.environ.pop("AI_CAD_FACTS", None)
os.environ.pop("ATHENA_ARM", None)
check("on for the product by default", D.facts_on())
os.environ["ATHENA_ARM"] = "freecad-plus"
check("off in a research arm, which stays what it was measured as", not D.facts_on())
os.environ["AI_CAD_FACTS"] = "1"
check("AI_CAD_FACTS=1 turns it on anywhere", D.facts_on())
os.environ.pop("ATHENA_ARM", None)
os.environ["AI_CAD_FACTS"] = "0"
check("AI_CAD_FACTS=0 turns it off", not D.facts_on())
for k, v in saved.items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v

# ═════════════════════════════════════════════════════════════════════════════
section("How a body that states a process can be made")

check("no body states a process: `make` is never asked",
      all(q != "make" for q, _ in m.calls), m.calls)
MADE = {"bodies": [{"name": "Base", "kind": "made", "process": "molded"},
                   {"name": "Hub", "kind": "made", "process": "machined"},
                   {"name": "Lid", "kind": "made", "process": "printed"}]}
MAKE = {"measured": True, "bodies": [
    {"body": "Base", "process": "molded", "measured": True, "pull": "+z",
     "undercut_mm2": 256.0, "pulls": [{"draft_bands": {"under_0.5_deg_mm2": 3200.0}}]},
    {"body": "Hub", "process": "machined", "measured": True, "unreachable_mm2": 0.0,
     "sharp_inside_corners": 4}]}
mk = Measure(interference={"pairs": []}, wall_thickness={"bodies": []}, make=MAKE)
said = " ".join(D.measured_facts(MADE, mk))
check("a molded and a machined body get their figures unasked, a printed one is left to "
      "`print`", "Base (molded) pulled +z: 256 mm2 undercut, 3200 mm2 under 0.5 deg" in said
      and "Hub (machined): 0 mm2 no tool axis reaches, 4 sharp inside corner(s)" in said
      and "Lid" not in said, said)
broke = " ".join(D.measured_facts(MADE, Measure(interference={"pairs": []},
                                                 wall_thickness={"bodies": []},
                                                 make=RuntimeError("no kernel"))))
check("a make that cannot run is NOT MEASURED, never silence",
      "How the bodies can be made: NOT MEASURED (no kernel)" in broke, broke)

raise SystemExit(report(min_checks=20))
