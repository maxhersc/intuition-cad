"""The design review's packet (`review_packet.py`, DESIGN_REVIEW.md), with no
kernel and no model: `measure` and `render` are fakes that record what they were
asked.

What is asserted is what the packet PROMISES a reader who did not build the
design: it carries the request and the list measured again, a `held` measured
with nothing stated beside what the list states, nothing of the builder's
reasoning, a measurement that failed as NOT MEASURED, a bounded and named set of
pictures chosen by rule, and it never invents any of it. The real kernel is
`test_kernel_review`.
"""

import tempfile
from pathlib import Path

from _harness import check, report, section

import acceptance
import llm
import review_packet as RP
import render_args

PNG = b"\x89PNG\r\n\x1a\n"


def box(name, lo, hi, part=None, kind="made", **kw):
    return {"name": name, "component": part, "kind": kind, "kind_stated": True,
            "volume_cm3": 1.5, "material": "PLA",
            "bounding_box_mm": {"min": list(lo), "max": list(hi)}, **kw}


def state(bodies=None, joints=True):
    bodies = bodies if bodies is not None else [
        box("Base", (0, 0, 0), (60, 40, 10), "base"),
        box("Servo", (20, 10, 10), (43, 22, 32), "mount.Servo", kind="bought"),
        box("Arm", (0, 0, 32), (100, 10, 36), "arm"),
    ]
    parts = {}
    for b in bodies:
        if b.get("component"):
            parts.setdefault(b["component"], []).append(b["name"])
    return {"bodies": bodies,
            "components": [{"name": n, "bodies": v, "is_grounded": n == "base"}
                           for n, v in parts.items()],
            "joints": [{"name": "shoulder"}] if joints else [],
            "parameters": [{"name": "secret_wall_choice", "value_mm": 2}],
            "timeline": [{"index": 0, "name": "SecretStep", "entity_type": "X"}],
            "sketches": [], "motion_links": []}


JOINTS = {"joints": [
    {"name": "shoulder", "motion": "revolute", "moving": "arm", "fixed": "base",
     "axis": "y", "origin_mm": [0, 5, 32], "min": -30.0, "max": 90.0, "suppressed": False},
    {"name": "spin", "motion": "revolute", "moving": "wheel", "fixed": "base",
     "axis": "z", "origin_mm": [0, 0, 0], "min": None, "max": None, "suppressed": False},
    {"name": "lift", "motion": "slider", "moving": "car", "fixed": "base",
     "axis": "z", "origin_mm": [0, 0, 0], "min": 0.0, "max": 20.0, "suppressed": False},
], "links": []}

WALLS = {"bodies": [
    {"body": "Base", "min_mm": 2.0, "thinnest": [
        {"thickness_mm": 2.0, "from_mm": [10, 20, 0], "to_mm": [10, 20, 2],
         "at_mm": [10, 20, 1]}]},
    {"body": "Arm", "min_mm": 0.4, "thinnest": [
        {"thickness_mm": 0.4, "from_mm": [50, 3, 33], "to_mm": [50, 3.4, 33],
         "at_mm": [50, 3.2, 33]}]},
], "skipped_kind": [{"body": "Servo", "kind": "bought"}]}


class Measures:
    def __init__(self, **broken):
        self.calls, self.broken = [], broken

    def __call__(self, query, **args):
        self.calls.append((query, args))
        if query in self.broken:
            raise llm.PipelineError(self.broken[query])
        return {
            "joint_records": JOINTS,
            "wall_thickness": WALLS,
            "interference": {"pairs": [{"a": "Base", "b": "Servo", "volume_mm3": 14.5,
                                        "centroid_mm": [21, 11, 10]}]},
            "held": {"summary": "NOT HELD: Servo can slide out +z"},
            "mass": {"bodies": [{"name": "Base", "mass_g": 12.0, "source": "table"}],
                     "missing": ["Servo"], "summary": "mass"},
            "part_pairs": {"parts": []},
            "sweep": {"summary": "shoulder: COLLISION arm / base at 61.2 deg"},
            "balance": {"summary": "over the base by 4 mm"},
            "statics": {"summary": "shoulder holds 0.0800 N*m"},
        }[query]


class Camera:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def __call__(self, paths, options):
        self.calls.append((dict(paths), dict(options)))
        if self.fail and self.fail(options):
            return {"status": "failure", "error": "KernelError: nothing is on the kept side"}
        for path in paths.values():
            Path(path).write_bytes(PNG)
        sec = options.get("section")
        drawn = {}
        if sec:
            drawn["section"] = {"axis": sec["axis"], "at": sec.get("at", 12.5), "keep": "-"}
        return {"status": "success", "drawn": drawn}


def items(*raw):
    return acceptance.merge([], list(raw))[0]


tmp = Path(tempfile.mkdtemp(prefix="athena-review-"))

section("What it was asked, measured again")
asked = RP.Asked(
    request="A small arm that lifts 50 g at 180 mm.", later=["make the base wider"],
    rules="PRINT ON A 0.4 NOZZLE",
    items=items({"id": "tall", "says": "at least 150 mm long", "kind": "size",
                 "axis": "longest", "min_mm": 150},
                {"id": "glue", "says": "holds", "kind": "held",
                 "bonded": [["Base", "Servo", "glued with CA"]]},
                {"id": "nice", "says": "looks finished", "kind": "stated"}),
    requirements=[(items({"id": "two", "says": "three bodies", "kind": "bodies",
                          "count": 3})[0], "three bodies", ""),
                  (None, "light", "it names no limit")])
(tmp / "01-old.png").write_bytes(PNG)
(tmp / "notes.txt").write_text("the person's own")
measures, camera = Measures(), Camera()
packet = RP.build(tmp, "arm", state(), asked, measures, camera)
text = packet.text
check("the packet says the reader did not build the design, and what an answer holds",
      RP.ROLE in text and "WHERE" in text and "MEASURED" in text and "BASIS" in text
      and "No score" in text)
check("the request, the later words and the person's rules are in it",
      "lifts 50 g at 180 mm" in text and "make the base wider" in text
      and "PRINT ON A 0.4 NOZZLE" in text)
check("the acceptance list is measured again: a failing size reads FAIL with its number",
      "FAIL tall" in text and "NOT MEASURED nice" in text, text[text.find("## What it must"):][:600])
check("project requirements are measured beside it, and a badly stated one is NOT MEASURED",
      "PASS two" in text and "NOT MEASURED ?: light" in text and "it names no limit" in text)
check("what the list STATES as glued is shown as a statement, with its words",
      "STATED by whoever wrote the list, not measured:" in text
      and 'Base and Servo: bonded (glue, a press fit), stated in item `glue`: "glued with CA"' in text)
held = [a for q, a in measures.calls if q == "held"]
check("what holds is measured with NOTHING stated (beside the item's own, which states it)",
      {} in held and "NOT HELD: Servo can slide out +z" in text, held)
check("the shared volume and the thinnest walls are there unasked",
      "Base and Servo 14.5 mm3" in text and "Arm 0.40 mm" in text)
check("the joints with their axes and limits, which the state does not carry",
      "shoulder: revolute, arm moves on base, axis y through (0, 5, 32), limits -30 to 90 deg" in text
      and "spin: revolute" in text and "no limits" in text)
check("a machine's sweep, balance and loads",
      "COLLISION arm / base at 61.2 deg" in text and "over the base by 4 mm" in text
      and "holds 0.0800 N*m" in text)
check("the bill of materials, with what has no mass called INCOMPLETE",
      "INCOMPLETE" in text and "no mass for" in text)
check("nothing of how it was built: no parameter, no step of the log",
      "secret_wall_choice" not in text and "SecretStep" not in text)
check("it is written to the folder, and only an earlier packet's pictures are removed",
      packet.path.read_text(encoding="utf-8") == text and not (tmp / "01-old.png").exists()
      and (tmp / "notes.txt").read_text() == "the person's own")
check("the same question is put to the kernel once",
      len([1 for q, a in measures.calls if q == "wall_thickness" and not a]) == 1,
      [q for q, _a in measures.calls])

section("The pictures")
names = [p.file for p in packet.pictures]
check("every picture exists and is listed with what it shows",
      all(p.path.exists() for p in packet.pictures)
      and all(f"- {p.file}: {p.caption}" in text for p in packet.pictures))
check("six sides, the first with names",
      len([n for n in names if any(k in n for k in ("iso-", "front", "right", "top"))]) >= 6
      and camera.calls[0][1].get("labels") is True, names)
whole = [o["section"]["axis"] for _p, o in camera.calls
         if "section" in o and "bodies" not in o and "at" not in o["section"]]
check("the whole design is cut once on each axis, seen onto the cut",
      whole == ["x", "y", "z"]
      and all(list(p) == [render_args.SECTION_FLAT[o["section"]["axis"]]]
              for p, o in camera.calls if "section" in o), whole)
round_ = [o for _p, o in camera.calls if "section" in o and "bodies" not in o
          and "at" in o["section"]]
check("a bought body gets a cut of EVERYTHING through its middle, across its shortest side",
      len(round_) == 1 and round_[0]["section"] == {"axis": "y", "at": 16.0}, round_)
alone = [o for _p, o in camera.calls if "bodies" in o]
check("each made object is cut alone, the one with the thinnest wall first",
      [o["bodies"] for o in alone] == [["Arm"], ["Base"]], alone)
check("  ...through that wall, in the plane holding the wall and the longer other side",
      alone[0]["section"] == {"axis": "z", "at": 33.0}, alone[0])
check("  ...and the bought body is not sectioned alone (its walls are the maker's)",
      all("Servo" not in o["bodies"] for o in alone))
poses = [o["pose"] for _p, o in camera.calls if "pose" in o]
check("each joint at its limits, every joint's farthest first; a limit at 0 and a joint "
      "with none are not drawn",
      poses == [{"shoulder": 90.0}, {"lift": 20.0}, {"shoulder": -30.0}], poses)
along = [list(p) for p, o in camera.calls if "pose" in o]
check("  ...a turning joint seen along its axis, a slider from a corner",
      along == [["front"], ["iso"], ["front"]], along)

section("The rules for a section")
b = [box("P", (0, 0, 0), (80, 40, 3))]
check("no wall measured: through the middle, across the shortest side",
      RP.section_for(b, {}) == ("z", 1.5, "through its middle"))
walls = {"P": {"thinnest": [{"thickness_mm": 0.5, "from_mm": [4, 5, 1], "to_mm": [4, 5, 1.5],
                             "at_mm": [4, 5, 1.25]}]}}
got = RP.section_for(b, walls)
check("a floor (a wall along z) is cut across y, the shorter of the others",
      got[:2] == ("y", 5.0) and "P 0.5 mm" in got[2], got)
check("a body with no box is not cut", RP.section_for([{"name": "Q"}], {}) is None)
check("objects: a part with its bodies, and each loose body",
      [(n, [b["name"] for b in g]) for n, g in RP.objects(state([
          box("A", (0, 0, 0), (1, 1, 1), "p"), box("B", (0, 0, 0), (1, 1, 1), "p"),
          box("C", (0, 0, 0), (1, 1, 1))]))] == [("p", ["A", "B"]), ("C", ["C"])])

section("Bounded, and what was not drawn is named")
many = [box(f"P{i}", (0, 0, i * 5), (20, 10, i * 5 + 2)) for i in range(9)] \
    + [box(f"M{i}", (0, 0, 0), (5, 5, 5), kind="bought") for i in range(5)]
JOINTS_MANY = {"joints": [dict(JOINTS["joints"][0], name=f"j{i}") for i in range(5)]}


class Many(Measures):
    def __call__(self, query, **args):
        if query == "joint_records":
            return JOINTS_MANY
        if query == "wall_thickness":
            return {"bodies": []}
        return super().__call__(query, **args)


camera = Camera()
big = RP.build(tmp / "big", "big", state(many), RP.Asked(), Many(), camera)
opts = [o for _p, o in camera.calls]
check("at most the capped number of part sections, bought sections and poses",
      len([o for o in opts if "bodies" in o]) == RP.MAX_PART_SECTIONS
      and len([o for o in opts if "at" in o.get("section", {}) and "bodies" not in o])
      == RP.MAX_BOUGHT_SECTIONS
      and len([o for o in opts if "pose" in o]) == RP.MAX_POSES)
check("what was left out is named in the packet: parts, bought bodies and poses",
      "sections through P6, P7, P8" in big.text and "M3, M4" in big.text
      and "poses j1 = -30" in big.text, big.not_drawn)
check("without a request, it says none was given", "NOT GIVEN" in big.text)
check("without a list, it says none was declared", "No acceptance list was declared." in big.text)

section("A measurement or a picture that fails")
broken = RP.build(tmp / "broken", "b", state(), RP.Asked(request="x"),
                  Measures(held="the take-apart timed out", sweep="no such joint",
                           mass="boom"),
                  Camera(fail=lambda o: "pose" in o))
check("a failed measurement reads NOT MEASURED with the reason, and the packet is still made",
      "NOT MEASURED: the take-apart timed out" in broken.text
      and "NOT MEASURED: no such joint" in broken.text and "NOT MEASURED: boom" in broken.text
      and "holds 0.0800 N*m" in broken.text)
check("a picture that could not be drawn is named with why, not silently missing",
      any("posed with shoulder" in n and "nothing is on the kept side" in n
          for n in broken.not_drawn)
      and not any("pose-" in p.file for p in broken.pictures), broken.not_drawn)
no_joints = Measures()
flat = RP.build(tmp / "flat", "f", state(joints=False), RP.Asked(), no_joints, Camera())
check("a design with no joint is not tested as a machine",
      "As a machine" not in flat.text
      and not any(q in ("sweep", "statics", "joint_records") for q, _a in no_joints.calls))
try:
    RP.build(tmp / "none", "n", {"bodies": []}, RP.Asked(), Measures(), Camera())
    empty = ""
except ValueError as exc:
    empty = str(exc)
check("an empty design has nothing to review, and says so", "no body" in empty, empty)


def cancelled(query, **args):
    raise llm.PipelineCancelled("stop")


try:
    RP.build(tmp / "stop", "s", state(), RP.Asked(), cancelled, Camera())
    stopped = False
except llm.PipelineCancelled:
    stopped = True
check("a stop is not swallowed into NOT MEASURED", stopped)

raise SystemExit(report(min_checks=34))
