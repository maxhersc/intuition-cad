"""Fit numbers have no default, and a joint says which part moves.

Both came out of the CAD-interface research (benchmark/research/REPORT.md, 2026-11-26):

* both typed hinged-box runs took `hinge`'s 0.35 mm-per-side default without
  stating it and failed the brief's 0.2–0.5 mm diametral pin fit. A number
  that decides whether two parts fit is the agent's to state, so `hinge` and
  `pin_socket` now refuse a new call without `clearance_mm`. A recipe saved
  before keeps building the part it was: a REPLAY fills the old default.
* a run declared two robot-arm joints backwards ("component_one: the first
  part"), losing five items. The slots now say which part moves, and `moving`
  / `fixed` are accepted as their names.

No kernel and no model: `fusion_actions.render` is pure.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fusion_actions                                   # noqa: E402
import one_agent                                        # noqa: E402

PASSED, FAILED = [], []


def check(label, ok, detail=""):
    (PASSED if ok else FAILED).append(label)
    print(("PASS  " if ok else "FAIL  ") + label + (f"  — {detail}" if detail and not ok else ""))


def section(title):
    print(f"\n═══ {title} ═══")


def report(min_checks):
    total = len(PASSED) + len(FAILED)
    if total < min_checks:
        print(f"\nRESULT: only {total} assertions ran, floor {min_checks}")
        return 1
    print(f"\nRESULT: {'ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED'}  ({total} assertions)")
    return 0 if not FAILED else 1


def refusal(action_id, args, replay=False):
    try:
        fusion_actions.render(fusion_actions.get(action_id), args, replay=replay)
    except fusion_actions.ActionError as exc:
        return str(exc)
    return ""


HINGE = {"base_body": "Box", "lid_body": "Lid", "edge": "max_y", "pin_dia_mm": 4}
PIN = {"pin_body": "Lower", "socket_body": "Upper", "center_x_mm": 0,
       "center_y_mm": 0, "base_z_mm": 10, "pin_dia_mm": 4, "pin_length_mm": 6}

section("a fit is stated, never defaulted")
for action_id, args, old in (("hinge", HINGE, 0.35), ("pin_socket", PIN, 0.2)):
    why = refusal(action_id, args)
    check(f"{action_id} without clearance_mm is refused", "clearance_mm" in why, why)
    check(f"  ...{action_id} says the fit is twice it",
          "twice" in why, why)
    check(f"{action_id} with clearance_mm renders",
          refusal(action_id, dict(args, clearance_mm=0.15)) == "")
    script = fusion_actions.render(fusion_actions.get(action_id),
                                   dict(args, clearance_mm=0.15))
    check(f"  ...{action_id} with the stated number", "clearance_mm=0.15" in script, script)
    old_script = fusion_actions.render(fusion_actions.get(action_id), args, replay=True)
    check(f"a REPLAY of an old {action_id} entry builds with the old {old}",
          f"clearance_mm={old}" in old_script, old_script)
    spec = next(t for t in one_agent.action_tools() if t["name"] == action_id)
    check(f"the {action_id} tool lists clearance_mm as required",
          "clearance_mm" in spec["input_schema"]["required"], spec["input_schema"]["required"])
    check(f"  ...{action_id} applied defaults offer none",
          "clearance_mm" not in fusion_actions._applied_defaults(fusion_actions.get(action_id)))

section("a joint says which part moves")
joint = fusion_actions.get("joint")
one = next(s for s in joint.slots if s.name == "component_one")
two = next(s for s in joint.slots if s.name == "component_two")
check("component_one is described as the part that MOVES", "MOVES" in one.describe, one.describe)
check("component_two as the part it moves relative to",
      "RELATIVE TO" in two.describe, two.describe)
spec = next(t for t in one_agent.action_tools() if t["name"] == "joint")
check("  ...and the agent's tool carries both sentences",
      "MOVES" in spec["input_schema"]["properties"]["component_one"]["description"]
      and "RELATIVE TO" in spec["input_schema"]["properties"]["component_two"]["description"])
by_role = {"joint_name": "shoulder", "moving": "Link1", "fixed": "Base",
           "motion": "revolute", "origin_x_mm": 0, "origin_y_mm": 0,
           "origin_z_mm": 40, "axis": "y"}
script = fusion_actions.render(joint, by_role)
check("moving= and fixed= are accepted",
      "component_one='Link1'" in script and "component_two='Base'" in script, script)
check("  ...but not beside the slot they name (two values is a conflict)",
      "moving" in refusal("joint", dict(by_role, component_one="Other")))

raise SystemExit(report(min_checks=19))
