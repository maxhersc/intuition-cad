"""The scorer reads a rigid joint as no joint (benchmark/measure.merge_rigid).

On 2026-12-03 the arm brief fell from about 0.9 of its items to 0.38 once
bought servos became parts of their own, each mounted rigidly on a link: the
scorer counted the mounts as joints of the chain. The documents below are the
shape the kernel wrote in those runs. Pure functions: no kernel, no FreeCAD
geometry is built.
"""
from _harness import check, report

from benchmark.measure import merge_rigid, order_chain


def part(name, bodies, grounded=False):
    return {"name": name, "bodies": bodies, "body_count": len(bodies),
            "is_grounded": grounded}


def joint(name, moving, fixed, motion="revolute"):
    return {"name": name, "motion": motion, "part_one": moving, "part_two": fixed}


PARTS = [part("Base", ["Base"], True), part("Turret", ["Turret"]),
         part("Upper", ["Upper"]), part("Fore", ["Fore"]),
         part("BaseServo", ["BaseServo"]), part("ElbowServo", ["ElbowServo"])]
MOUNTS = [joint("mount_BaseServo", "BaseServo", "Base", "rigid"),
          joint("mount_ElbowServo", "ElbowServo", "Upper", "rigid")]


def check_chain(label, turning):
    doc = {"joints": MOUNTS + turning, "parts": PARTS, "loose_bodies": []}
    merged = merge_rigid(doc)
    ordered, problems = order_chain(merged["joints"], merged["parts"])
    check(f"{label}: three turning joints make one chain", not problems
          and [j["name"] for j in ordered] == ["base", "shoulder", "elbow"],
          f"{problems} {[j['name'] for j in ordered]}")
    return merged


# the joint declared on the made links
check_chain("joints on the links", [joint("base", "Turret", "Base"),
                                    joint("shoulder", "Upper", "Turret"),
                                    joint("elbow", "Fore", "Upper")])
# the joint declared on the servo, as the agent also wrote it
m = check_chain("joints on the servos", [joint("base", "Turret", "BaseServo"),
                                         joint("shoulder", "Upper", "Turret"),
                                         joint("elbow", "Fore", "ElbowServo")])
by = {p["name"]: p for p in m["parts"]}
check("the carrier keeps its name and gains the servo's body",
      by["Base"]["bodies"] == ["Base", "BaseServo"] and by["Upper"]["bodies"] == ["Upper", "ElbowServo"])
check("the merged parts are gone", "BaseServo" not in by and "ElbowServo" not in by)
check("the grounded flag stays", by["Base"]["is_grounded"] is True)
check("what was merged is recorded", by["Upper"]["merged"] == ["ElbowServo"])

# a servo that carries the grounded flag keeps it
doc = {"joints": [joint("mount_S", "S", "B", "rigid")],
       "parts": [part("S", ["S"], True), part("B", ["B"])]}
m = merge_rigid(doc)
check("a grounded member names the merged part", m["parts"][0]["name"] == "S"
      and m["parts"][0]["is_grounded"] and m["joints"] == [])

plain = {"joints": [joint("base", "Turret", "Base")], "parts": PARTS[:2]}
check("a document with no rigid joint is returned as it was", merge_rigid(plain) is plain)
check("nothing is nothing", merge_rigid(None) is None)
off = {"joints": [dict(MOUNTS[0], is_suppressed=True)], "parts": PARTS}
check("a suppressed rigid joint merges nothing", merge_rigid(off) is off)

raise SystemExit(report(min_checks=9))
