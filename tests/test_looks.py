"""The looks score: its signals, the judge's verdict, and calibration.

`benchmark/looks.py` scores how real and finished a built part looks, apart
from the function checklist: a judged score on the owner's rubric and measured
signals. These are its parts with no model and no CAD; a live judgement was
made by hand (2026-11-27: an exp2 robot arm of plain blocks scored 2, "a rough
first-pass prototype").
"""
from _harness import check, report, section

from benchmark import looks

section("signals from the kernel's state")
state = {"bodies": [
    {"name": "A", "edge_count": 12, "tangent_edges": 0, "face_count": 6},
    {"name": "B", "edge_count": 30, "tangent_edges": 12, "face_count": 20},
    {"name": "C", "error": "could not measure"}]}
s = looks.signals(state)
check("rounded share is tangent edges over all edges", s["rounded_edge_share"] == round(12 / 42, 3), s)
check("faces per body, the fewest, and the bare boxes", s["faces_per_body"] == 13.0
      and s["min_faces_body"] == 6 and s["primitive_bodies"] == 1, s)
check("a body that could not be measured is left out", s["bodies"] == 2)
check("no bodies is said, not divided by", looks.signals({"bodies": []}) == {"bodies": 0})

section("the judge's verdict is read, never guessed")
v = looks.parse_verdict('Here: {"score": 3, "recognisable": true, "proportions": true, '
                        '"features": false, "finish": "yes", "why": "ok"}')
check("score and marks", v["score"] == 3.0 and v["recognisable"] and not v["features"], v)
check("a mark that is not literally true is false", v["finish"] is False)
for label, text in (("no JSON", "it looks fine"), ("a score of 7", '{"score": 7}'),
                    ("a text score", '{"score": "4"}'), ("a boolean score", '{"score": true}'),
                    ("the usage limit", "You've hit your session limit"),
                    ("the weekly limit", "You've hit your weekly limit · resets Dec 1")):
    check(f"{label} is an error, not a score", "error" in looks.parse_verdict(text))

section("calibration against the owner")
check("Spearman of a perfect order is 1", abs(looks.spearman([1, 2, 3, 4], [2, 3, 4, 5]) - 1) < 1e-9)
check("  ...and of a reversed one -1", abs(looks.spearman([1, 2, 3, 4], [4, 3, 2, 1]) + 1) < 1e-9)
check("  ...ties take their average rank", abs(looks.spearman([1, 1, 2, 3], [1, 2, 3, 4]) - 0.9486832980505138) < 1e-9)
check("  ...and under three parts there is no answer", looks.spearman([1, 2], [1, 2]) is None)
owner = {f"p{i}": {"score": sc, "features": sc > 2} for i, sc in enumerate([1, 2, 3, 4, 5, 2])}
close = {f"p{i}": {"score": sc, "features": sc > 2} for i, sc in enumerate([1, 2, 4, 4, 5, 2])}
far = {f"p{i}": {"score": sc} for i, sc in enumerate([5, 4, 3, 2, 1, 4])}
c = looks.compare(owner, close)
check("a judge that ranks as the owner does and is within a point is trusted",
      c["trusted"] and c["n"] == 6 and c["mean_abs_diff"] < 1, c)
check("  ...and the marks' agreement is reported", c["mark_agreement"]["features"] == 1.0)
check("a judge that ranks the other way is not", not looks.compare(owner, far)["trusted"])
check("parts the owner did not rate are not compared",
      looks.compare({"p0": {"score": 3}}, {"p0": {"score": 3}, "p9": {"score": 1}})["n"] == 1)

raise SystemExit(report(min_checks=20))
