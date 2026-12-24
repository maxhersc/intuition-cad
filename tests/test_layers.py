"""The layers of a printed part, without a kernel (`kernel/athena_kernel/layers.py`, the
`[print]` table's `up` in `print_settings.py`, docs/sim/layers.md): where the build direction
comes from, the off-axis modulus, what the layers see of a stress, which criterion governs,
the closed forms' judgement and the six ways up inside a time limit. The hand-worked
numbers are in the comments; the finite-element side is `tests/test_kernel_layers.py`.
"""
import importlib
import math
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

import one_agent
import print_settings

L = importlib.import_module("athena_kernel_print.layers")
S = importlib.import_module("athena_kernel_print.structural")
NotMeasured = importlib.import_module("athena_kernel_print.stress_inputs").NotMeasured
fem = importlib.import_module("athena_kernel_print.fem")

SRC = "datasheet: the case's own numbers"
MAT = {"E": (3.5, "datasheet", SRC), "nu": (0.35, "datasheet", SRC)}


def frame(table=None, names=("arm",), nu=True, **more):
    given = {"E_across_gpa": 2.0, "interlayer_mpa": 20, **more}
    return L.parse_print_frame(given, MAT if nu else {**MAT, "nu": None}, SRC, table, list(names))


def why(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except NotMeasured as exc:
        return str(exc.args[0])
    return ""


h = math.sqrt(0.5)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


section("where the build direction comes from")
f = frame(up="+x")
check("the call's `up`", f["build"] == (1.0, 0.0, 0.0) and "in the call" in f["from"], f["from"])
check("`build_axis` still names it", frame(build_axis="x")["build"] == (1.0, 0.0, 0.0))
check("a vector is made a unit vector", close(frame(up=[0, 3, 4])["build"][2], 0.8))
f = frame({"up": "-y"})
check("else the project's `up`", f["build"] == (0.0, -1.0, 0.0) and "project.toml" in f["from"], f["from"])
f = frame({"up": {"arm": "+x", "base": "+z"}})
check("  ...by body when it is a table", f["build"] == (1.0, 0.0, 0.0), f["build"])
f = frame({"up": {"base": "+x"}, "layer_mm": 0.2})
check("a body the table does not name stands as it is, and the answer says so",
      f["build"] == (0.0, 0.0, 1.0) and "as the body stands" in f["from"], f["from"])
check("the call wins over the table", frame({"up": "x"}, up="y")["build"] == (0.0, 1.0, 0.0))
f = frame({"up": "sideways"})
check("a table `up` that is no direction is named and not used",
      f["build"] == (0.0, 0.0, 1.0) and any("project.toml" in n for n in f["notes"]), f["notes"])
check("`up` and `build_axis` that disagree are not chosen between", "give one" in why(frame, up="x", build_axis="z"))
check("  ...one line either way up is the same", frame(up="x", build_axis="-x")["build"][0] == 1.0)
f = frame({"up": {"a": "x"}}, ("a", "b"))
check("a body the table leaves out beside one it names: the same way up, and said",
      f["build"] == (1.0, 0.0, 0.0) and any("nothing of b" in a for a in f["assumptions"]), f["notes"])
check("bodies the table prints different ways up are not analysed as one",
      "different ways up" in why(frame, {"up": {"a": "x", "b": "z"}}, ("a", "b")))
check("a section with no body has no way it stands", "`print_frame.up` is needed"
      in why(L.parse_print_frame, {"E_across_gpa": 2}, MAT, SRC, None, [], False))
check("a missing modulus across is NOT MEASURED naming it",
      "E_across_gpa" in why(L.parse_print_frame, {"up": "x"}, MAT, SRC))

section("the off-axis modulus")
# E1 3.5, E3 2.0, nu 0.35, G = 2/(2 x 1.35) = 0.740741: 1/E(45) = (1/3.5 + 1/2 + 1/G - 0.7/3.5)/4
#   = (0.285714 + 0.5 + 1.35 - 0.2)/4 = 0.483929, E = 2.066421 GPa
f = frame(up="x")
check("across the layers it is E_across", L.modulus_along(f, (1, 0, 0))[0] == 2.0)
check("along them it is E", L.modulus_along(f, (0, 0, 1))[0] == 3.5)
e, angle, how = L.modulus_along(f, (1, 0, 1))
check("at 45 degrees 2.066421 GPa, its shear modulus named as calculated",
      close(e, 2.066421) and close(angle, 45) and "CALCULATED" in how, (e, angle, how))
e, _, how = L.modulus_along(frame(up="x", G_across_gpa=1.0), (1, 0, 1))
# (0.285714 + 0.5 + 1 - 0.2)/4 = 0.396429 -> 2.522523
check("a stated shear modulus is used and named", close(e, 2.522523) and "stated" in how, (e, how))
check("a very different angle: 30 degrees from the build direction",
      # sin^4 = 0.0625, cos^4 = 0.5625, s2c2 = 0.1875: 0.017857 + 0.28125 + 0.1875 x 1.15 = 0.514732
      close(L.modulus_along(f, (math.cos(math.radians(30)), math.sin(math.radians(30)), 0))[0],
            1.942759, 1e-5))
bare = frame(up="x", nu=False)
check("with no Poisson's ratio only an angle needs one",
      L.modulus_along(bare, (1, 0, 0))[0] == 2.0 and "poisson" in why(L.modulus_along, bare, (1, 0, 1)))

# soft across its layers: nu13 is the strain across over the strain along, so its minor ratio is
# nu x 0.3 / 3.5 and the material is stable (1 - 0.35 - 2 x 0.1225 x 0.0857 = 0.629)
check("a print very soft across its layers is a material like any other",
      L.modulus_along(frame(up="x", E_across_gpa=0.3), (1, 0, 0))[0] == 0.3)
# 1 - 0.35 - 2 x 0.1225 x 10 / 3.5 = -0.05
check("  ...and one that cannot exist is not solved", "no stable material" in why(frame, up="x", E_across_gpa=10))
at45 = L.shear_modulus(frame(up="x"), (h, 0.0, h))
# a shear is a pull and a push at 45 degrees: 1/G = 1/E1 + 1/E3 + 2 nu/E1 = 0.985714
check("the shear modulus a member meets: across the layers, side by side, and at 45 degrees",
      close(L.shear_modulus(frame(up="x"), (1.0, 0.0, 0.0)), 740.7407, 1e-5)
      and close(L.shear_modulus(frame(up="x"), (0.0, 1.0, 0.0)), 3500 / 2.7, 1e-5)
      and close(at45, 1000 / 0.985714, 1e-5), at45)
check("  ...with no Poisson's ratio, only a stated one", L.shear_modulus(bare, (1.0, 0.0, 0.0)) is None
      and L.shear_modulus(frame(up="x", nu=False, G_across_gpa=0.2), (1.0, 0.0, 0.0)) == 200.0)

section("what the layers see of a stress, and which criterion governs")
pull = (10, 0, 0, 0, 0, 0)
snn, shear, within = L.layer_stresses(pull, (h, 0, h))
check("10 MPa at 45 degrees: 5 across, 5 of shear, 5 within",
      close(snn, 5) and close(shear, 5) and close(within, 5), (snn, shear, within))
yld = (40.0, "datasheet", SRC)
found = {L.TENSION: (10.0, None), L.WITHIN: (15.0, None), L.SHEAR: (9.0, None)}
got = L.govern(found, L.strengths(frame(), yld))
check("the lowest strength over stress governs: 20/10 across against 40/15 within",
      got["governs"] == L.TENSION and got["safety_factor"] == 2.0, got)
check("shear is judged only against a stated strength",
      "NOT MEASURED" in got["criteria"][2]["judged"])
got = L.govern(found, L.strengths(frame(interlayer_shear_mpa=12), yld))
check("  ...and then it can govern: 12/9", got["governs"] == L.SHEAR and got["safety_factor"] == 1.333, got)
got = L.govern(found, L.strengths(frame(), None))
check("with a strength missing, what governs is NOT MEASURED naming it, the other still judged",
      got["governs"] is None and "`yield_mpa`" in got["governs_note"]
      and got["lowest_judged"]["safety_factor"] == 2.0, got)
block = L.material_block(frame(up="x"), yld)
check("the weakest and the softest direction are said",
      block["weakest"].startswith("across the layers (along +x): 20 MPa")
      and block["softest"].startswith("across the layers: 2 GPa"), block)
check("a bond as strong as the plastic is not called weaker",
      "alike" in L.material_block(frame(interlayer_mpa=40), yld)["weakest"])

section("a beam and a column in closed form")
# 10 x 10 mm cantilever, 100 mm, 20 N: M c / I = 2000 x 5 / 833.33 = 12 MPa, V 1.5 / A = 0.3 MPa
sec = {"rect": [10, 10]}
ans = S.beam("cantilever_tip", 100, sec, 2.0, SRC, load_n=20, yield_mpa=40)
across = {**frame(up="x"), "yield": yld}
got = L.beam_layers(ans, (1.0, 0.0, 0.0), across, sec, "cantilever_tip")
crit = {c["criterion"]: c["stress_mpa"] for c in got["criteria"]}
check("layers across the span: 12 MPa pulls them apart, 0.3 slides them, tension governs at 20/12",
      crit == {L.TENSION: 12.0, L.WITHIN: 0.0, L.SHEAR: 0.3, L.PRESSED: 12.0} and got["governs"] == L.TENSION
      and got["safety_factor"] == 1.667, got)
got = L.beam_layers(ans, (0.0, 0.0, 1.0), across, sec, "cantilever_tip")
crit = {c["criterion"]: c["stress_mpa"] for c in got["criteria"]}
check("layers through the depth: none across them, 0.3 slides them, 12 within governs at 40/12",
      crit == {L.TENSION: 0.0, L.WITHIN: 12.0, L.SHEAR: 0.3, L.PRESSED: 0.0} and got["governs"] == L.WITHIN
      and got["safety_factor"] == 3.333, got)
got = L.beam_layers(ans, (0.0, 1.0, 0.0), across, sec, "cantilever_tip")
check("layers side by side across the width: the bending slides none",
      got["criteria"][2]["stress_mpa"] == 0.0, got["criteria"])
got = L.beam_layers(S.beam("cantilever_tip", 100, {"tube": [10, 8]}, 2.0, SRC, load_n=5),
                    (0.0, 0.0, 1.0), across, {"tube": [10, 8]}, "cantilever_tip")
check("a tube's shear stress is NOT MEASURED, not guessed", "NOT MEASURED" in got["transverse_shear_mpa"])
check("  ...nor given as 0 on the layers it slides", got["criteria"][2]["stress_mpa"] is None
      and "shear on them NOT MEASURED" in got["says"], got["criteria"][2])
got = L.beam_layers(S.beam("cantilever_tip", 100, {"tube": [10, 8]}, 2.0, SRC, load_n=5), (0.0, 0.0, 1.0),
                    {**frame(up="z", interlayer_shear_mpa=0.2), "yield": yld}, {"tube": [10, 8]}, "cantilever_tip")
check("  ...and with a strength to hold it to, what governs is NOT MEASURED",
      got["governs"] is None and "shear on the layers" in got["governs_note"], got["governs_note"])
# 4 mm long, 20 N: 80 x 5 / 833.33 = 0.48 MPa of bending, 0.3 of shear. Layers at 45 degrees feel
# half the bending and, at the middle of the depth, all of the shear, pulling or pressing with the
# side they lean to and with the way the load acts: 0.24 k + 0.3 (1 - k^2) is most at k = 0.4, 0.348
stub = S.beam("cantilever_tip", 4, sec, 2.0, SRC, load_n=20, yield_mpa=40)
lean = [L.beam_layers(stub, d, across, sec, "cantilever_tip")["criteria"][0]["stress_mpa"]
        for d in ((h, 0.0, h), (h, 0.0, -h))]
check("layers leaning one way or the other: 0.348 MPa across them, shear and bending together",
      lean == [0.348, 0.348], lean)
got = L.beam_layers(ans, (1.0, 0.0, 0.0), {**frame(up="x", interlayer_mpa=60), "yield": yld}, sec, "cantilever_tip")
check("a bond stronger than the plastic: the pressed side governs at 40/12, not the pulled one at 60/12",
      got["governs"] == L.PRESSED and got["safety_factor"] == 3.333, got["criteria"])
check("a shear nobody gave a strength for is said beside what governs",
      "NOT judged" in got["not_judged"] and got["not_judged"] in got["says"])
col = S.buckle(200, sec, 2.0, SRC, end="fixed_free", yield_mpa=40, load_n=50)
got = L.column_layers(col, (1.0, 0.0, 0.0), across)
# pi^2 x 2000 x 833.33 / 400^2 = 102.808 N, over 50 N = 2.056
check("a slender column: buckling governs at 2.056, its layers pressed, not pulled",
      got["governs"] == "buckling" and got["safety_factor"] == 2.056
      and got["critical"]["main_stress_is"] == "compression", got)
short = S.buckle(20, sec, 2.0, SRC, end="fixed_free", yield_mpa=40, load_n=1000)
got = L.column_layers(short, (1.0, 0.0, 0.0), across)
check("a stocky one yields first: 40 MPa x 100 mm2 / 1000 N = 4",
      got["governs"] == L.YIELDING and got["safety_factor"] == 4.0, got)
weak = {**frame(up=[1, 0, 1], interlayer_shear_mpa=0.2), "yield": yld}
got = L.column_layers(col, (h, 0.0, h), weak)
# 1.02808 MPa pressed at 45 degrees slides the layers at 0.51404: 0.2 / 0.51404 x 2.056 = 0.8
check("layers at an angle can slide before it buckles", got["governs"] == L.SHEAR
      and close(got["safety_factor"], 0.8, 1e-3), got)
got = L.column_layers(S.buckle(20, sec, 2.0, SRC, end="fixed_free", yield_mpa=40, load_n=1000), (h, 0.0, h),
                      {**frame(up=[1, 0, 1], interlayer_shear_mpa=16), "yield": yld})
# 16 MPa of shear is 32 MPa pressed at 45 degrees, before the 40 it yields at: 3200 N over 1000
check("a stocky one whose layers slide first says so, and that its factor is a ceiling",
      got["governs"] == L.SHEAR and got["safety_factor"] == 3.2 and "at most" in got["safety_factor_is"]
      and "at most 3.2" in got["says"], got)
check("without a yield stress what governs is NOT MEASURED", "yield_mpa" in L.column_layers(
      S.buckle(200, sec, 2.0, SRC), (1.0, 0.0, 0.0), frame(up="x"))["governs_note"])

section("six ways up, inside a time limit")
calls = []


def solve(turned):
    calls.append(L.label(turned["build"]))
    return {"complete": True, "governs": L.WITHIN, "safety_factor": 2.0}


base = {"complete": True, "governs": L.TENSION, "safety_factor": 0.5}
rows = L.six_ways(frame(up="-x"), base, solve, time.monotonic() + 100, 1.0)
check("six rows from two more solves: opposite ways up share one, the analysed one is not redone",
      [r["up"] for r in rows] == ["+z", "-z", "+x", "-x", "+y", "-y"] and calls == ["+z", "+y"], calls)
changed = L.compare(rows, base)
check("those that change what governs and the verdict are listed",
      [c["up"] for c in changed] == ["+z", "-z", "+y", "-y"] and len(changed[0]["changes"]) == 2, changed)
rows = L.six_ways(frame(up="x"), base, solve, time.monotonic() + 5, 60.0)
check("a solve that would not fit what is left is not started and says so",
      not rows[0]["complete"] and "NOT REACHED" in rows[0]["why"] and rows[2]["complete"]
      and len(calls) == 2, rows[0])
words = L.orientation_words(rows, "+x", [("governs", "governs")], [])
check("  ...in the words too, and nothing is said to be unchanged", "NOT REACHED" in words
      and "None changes" not in words, words)


rows = [{"up": u, "complete": True, "governs": None, "safety_factor": None} for u in ("+z", "+x")]
L.compare(rows, {"governs": None, "safety_factor": None})
words = L.orientation_words(rows, "+x", [("governs", "governs")], [])
check("with a strength missing, no way up is said to change nothing", "None changes" not in words
      and "NOT MEASURED for +z, +x" in words, words)


def broken(turned):
    raise fem.Unavailable("ccx stopped")


rows = L.six_ways(frame(up="x"), base, broken, time.monotonic() + 100, 1.0)
check("a solve that failed is NOT MEASURED with the reason, not called late",
      rows[0]["why"] == "NOT MEASURED: ccx stopped", rows[0])

section("an infill's core keeps the walls' ratio")
walls = L.scaled({1: fem.Material(140.0, 0.35, 1.0), 6: fem.Material(3500.0, 0.35, 5.0)}, frame(up="x"))
check("every modulus of the core is the walls' by one factor, Poisson's ratios unchanged",
      all(close(c, w * 0.04) for c, w in zip(walls[1].ortho[:3] + walls[1].ortho[6:],
                                             walls[6].ortho[:3] + walls[6].ortho[6:]))
      and walls[1].ortho[3:6] == (0.35,) * 3 and walls[1].density_t_mm3 == 1.0, walls)

section("`up` in the project's [print] table")
root = Path(tempfile.mkdtemp(prefix="athena-layers-"))
given = {"body": "arm"}
check("no [print] table: the call is handed on as it was", print_settings.layers_for_call(given, root) is given)
(root / "project.toml").write_text("[print]\nsource = \"measured: calipers\"\nlayer_mm = 0.2\nup = \"+x\"\n")
got = print_settings.layers_for_call(given, root)["print_table"]
check("the way up, and the layer height with its source and where it came from",
      got["up"] == "+x" and got["layer_mm"] == 0.2 and "project.toml" in got["layer_source"], got)
check("`up` is no setting of the print check, and is not called a stray one",
      "settings_notes" not in print_settings.for_call({"body": "arm"}, root)
      and "up" not in print_settings.for_call({"body": "arm"}, root))
before = print_settings.signature(root)
(root / "project.toml").write_text("[print]\nlayer_mm = 0.2\n[print.up]\narm = [0, 1, 0]\n")
check("[print.up] states it by body", print_settings.layers_for_call(given, root)["print_table"]["up"]
      == {"arm": [0, 1, 0]} and print_settings.signature(root) != before)

section("the agent is told")
check("the five queries' help names the arguments", all(
    all(w in one_agent.SIMULATE_DETAIL[q] for w in ("print_frame {up", "interlayer_shear_mpa", "orientations"))
    for q in print_settings.LAYERED))
check("the description says which take them", "beam, buckle, stress, modal and buckling take print_frame "
      "(layers weaker across) and orientations" in one_agent.SIMULATE_HELP and len(one_agent.SIMULATE_HELP) <= 5200)

raise SystemExit(report(min_checks=58))
