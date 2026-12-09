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

section("a rerun keeps verdicts and judges errors again")
import json as _json, tempfile as _tf  # noqa: E401,E402
from pathlib import Path as _P  # noqa: E402


class _NoKernel:
    def __init__(self):
        self.calls = 0

    def view(self, step, where):
        self.calls += 1
        return [], {"bodies": []}


_real_judge = looks.judge_images
looks.judge_images = lambda images, brief, model: {"score": 3.0, "why": "fresh"}
try:
    with _tf.TemporaryDirectory() as _d:
        kept, cut = _P(_d, "kept"), _P(_d, "cut")
        for f in (kept, cut):
            f.mkdir()
            (f / "part.step").write_text("")
        (kept / "looks.json").write_text(_json.dumps({"judge": {"score": 4.0}}))
        (cut / "looks.json").write_text(_json.dumps({"judge": {"error": "usage limit: You've hit your session limit"}}))
        k = _NoKernel()
        check("a saved verdict is returned and not judged again",
              looks.judge_run(kept, None, k)["judge"]["score"] == 4.0 and k.calls == 0)
        r = looks.judge_run(cut, None, k)
        check("  ...but a saved limit error is judged again, and the new verdict saved",
              k.calls == 1 and r["judge"]["score"] == 3.0
              and _json.loads((cut / "looks.json").read_text())["judge"]["score"] == 3.0, r)
finally:
    looks.judge_images = _real_judge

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

section("where the benchmark lives (docs/LINUX.md)")
import importlib as _il, sys as _sys  # noqa: E401,E402
_saved = _sys.platform
try:
    _sys.platform = "darwin"
    check("on macOS it is the shared folder it always was",
          _il.reload(looks).BENCH_DEFAULT == "/Users/Shared/athena-bench")
    _sys.platform = "linux"
    _linux = _il.reload(looks).BENCH_DEFAULT
    check("on Linux, where there is no /Users, a folder outside home everyone may write",
          _linux == "/var/tmp/athena-bench" and not _linux.startswith(str(_P.home())), _linux)
finally:
    _sys.platform = _saved
    _il.reload(looks)

raise SystemExit(report(min_checks=24))
