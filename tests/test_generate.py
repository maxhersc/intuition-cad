"""`generate` without a kernel (`generate.py`, docs/design/GENERATIVE_DESIGN.md): what is
asked, the program a candidate is, and that no figure reads better than it was measured."""
import contextlib

from _harness import check, report, section

import generate as G

ASK = {"keep": ["Wall", "Tip"], "avoid": ["Clear"], "fixed": ['Wall:faces(at="min x")'],
       "loads": [{"at": 'Tip:faces(at="max z")', "force_n": [0, 0, -100]}]}
PETG = {"name": "PETG", "E_gpa": 2, "poisson": 0.38, "density_g_cm3": 1.25, "yield_mpa": 50,
        "source": "datasheet: x"}
ALU = {"name": "Al", "E_gpa": 70, "poisson": 0.33, "density_g_cm3": 2.7, "yield_mpa": 270,
       "process": "machined"}


def refused(args, word):
    try:
        G.spec_of(args)
    except G.GenerateError as exc:
        return word in str(exc)
    return False


section("what is asked")
spec = G.spec_of(ASK)
check("three volumes when none are named", spec.volumes == list(G.VOLUMES))
check("nothing to hold, load or grow around is refused in words",
      refused({**ASK, "fixed": []}, "fixed") and refused({**ASK, "loads": []}, "loads")
      and refused({**ASK, "keep": []}, "keep"))
check("a face in `keep` is refused: it would keep nothing",
      refused({**ASK, "keep": ["Wall:faces(at=\"min x\")"]}, "whole bodies"))
check("a misspelled argument is refused, not run without",
      refused({**ASK, "volume": 0.1}, "no `volume`"))
check("a solve longer than the harness waits is refused", refused({**ASK, "solve_limit_s": 5000},
      "solve_limit_s"))
check("a body named only as held or loaded is kept too",
      G.spec_of({**ASK, "keep": ["Wall"]}).keep == ["Wall", "Tip"])
check("  ...but one that is kept clear is not", G.spec_of(
    {**ASK, "loads": [{"at": "Clear", "force_n": [0, 0, -1]}]}).keep == ["Wall", "Tip"])

section("the shapes and their programs")
spec = G.spec_of({**ASK, "volumes": [0.2, 0.4], "materials": [PETG, ALU]})
shapes = G.shapes_of(spec)
check("materials share their shapes, grown at the first's ratio",
      len(shapes) == 2 and {s.poisson for s in shapes} == {0.38})
check("a material with its own smallest feature has its own shapes", len(G.shapes_of(G.spec_of(
    {**ASK, "materials": [PETG, {**ALU, "min_feature_mm": 4}]}))) == 6)
text = G.snippet(spec, shapes[0])
compile(text, "snippet", "exec")
check("the program derives its own space and keeps holes clear",
      "space=" not in text and "clear_holes=True" in text and "'Wall'" in text, text)
alt = G.Alternative(1, shapes[0], PETG)
code = "add_body('Wall', 1)\nadd_body('Tip', 2)\nadd_body('Clear', 3)\n"
check("the file it writes leaves only the part", all(
    f"remove_body('{n}')" in G.file_text(code, spec, alt) for n in ("Wall", "Tip", "Clear")))

section("sized for strength")
two = G.spec_of({**ASK, "materials": [PETG, ALU], "limits": {"min_safety_factor": 2.5}})
sized = [s for s in G.shapes_of(two) if s.max_stress]
check("one light shape per allowed stress, beside the stiffer ones",
      [s.max_stress for s in sized] == [20.0, 108.0]
      and [s.volume for s in G.shapes_of(two) if not s.max_stress] == list(G.STIFFER))
check("  ...judged only in the material it was sized for",
      [m["name"] for m in G._mine(two, sized[1])] == ["Al"])
check("volumes the caller chose are not added to unless a safety factor is asked",
      not any(s.max_stress for s in G.shapes_of(G.spec_of({**ASK, "volumes": [0.2],
                                                           "materials": [PETG]}))))


def as_measured(shape, stress, estimate, volume=1000.0):
    shape.info = {"estimated_peak_mpa": estimate, "pieces": 1}
    shape.stress = {0.38: ({"measured": True, "von_mises_under_mpa": stress}, 2.0)}
    shape.volume_mm3 = volume
    return shape


weak = as_measured(G.shapes_of(two)[0], 40.0, 20.0)
again = G._again(two, weak)
check("one that measured twice too weak is grown for less than half the stress",
      again is not None and 0.4 * 20 < again.max_stress < 0.5 * 20, again)
check("one that holds is left alone",
      G._again(two, as_measured(G.shapes_of(two)[0], 16.0, 20.0)) is None)
check("one already as thin as the grid lets it be is not grown again to be thinner",
      G._again(two, as_measured(G.shapes_of(two)[0], 4.0, 8.0)) is None)
check("a regrown one replaces it when it is the stronger",
      G._better(weak, as_measured(G._again(two, weak), 18.0, 9.0, 2000.0)))
check("  ...and not when both hold and it is the heavier",
      not G._better(as_measured(G.shapes_of(two)[0], 10.0, 20.0),
                    as_measured(G.shapes_of(two)[0], 12.0, 20.0, 2000.0)))

section("load cases")
cases = G.spec_of({**ASK, "loads": [
    {"at": "Tip", "force_n": [0, 0, -9], "case": "down"},
    {"at": "Tip", "force_n": [0, 5, 0], "case": "side"}], "materials": [PETG]})
check("each case is solved with its own loads only",
      [l["force_n"][1] for l in G.stress_args(cases, PETG, "side")["loads"]] == [5.0]
      and "'case': 'down'" in G.snippet(cases, G.shapes_of(cases)[0]))
row = lambda d, s: {"measured": True, "max_displacement_mm": d, "von_mises_under_mpa": s}
check("the worst of each figure counts", (lambda w: (w["max_displacement_mm"],
      w["von_mises_under_mpa"]))(G._worst([row(1, 9), row(2, 5)])) == (2, 9))
check("a case that was not measured leaves the whole NOT MEASURED",
      not G._worst([row(1, 9), {"measured": False, "summary": "no"}])["measured"])

section("what reads as measured")
for s in shapes:
    s.ran, s.volume_mm3, s.info = True, 100_000 * s.volume, {"pieces": 1, "unjoined_keeps": []}
solved = {"measured": True, "max_displacement_mm": 1.0, "von_mises_under_mpa": 10.0, "peak_mpa": 30.0}
shapes[0].stress = {0.38: (solved, 2.0), 0.33: (solved, 70.0)}
shapes[1].stress = {0.38: ({"measured": False, "summary": "NOT MEASURED: no"}, 2.0)}
spec = G.spec_of({**ASK, "volumes": [0.2, 0.4], "materials": [PETG, {**PETG, "name": "stiff",
                  "E_gpa": 4}], "limits": {"max_mass_g": 1000}})
alts = G.alternatives_of(spec, shapes)
by = {(a.shape.volume, a.material["name"]): a for a in alts}
check("twice the modulus is half the movement at the same stress",
      by[0.2, "stiff"].displacement_mm == 0.5 and by[0.2, "stiff"].stress_mpa == 10.0
      and by[0.2, "PETG"].displacement_mm == 1.0)
check("mass is volume times the stated density", by[0.2, "PETG"].mass_g == 25.0)
check("a stress that was not made is NOT MEASURED even when only mass is limited",
      by[0.4, "PETG"].unmeasured == ["stress"], by[0.4, "PETG"])
check("  ...and the table does not say it meets all",
      "meets all" not in [l for l in G.table(alts, shapes, spec, 1, {}).splitlines()
                          if l.startswith(f"{by[0.4, 'PETG'].number} |")][0])
check("the stiffer one beats the other of the same mass", by[0.2, "stiff"].front
      and not by[0.2, "PETG"].front)
guess = G.alternatives_of(G.spec_of({**ASK, "materials": [ALU]}), [shapes[0]])[0]
check("a figure with no source is named as an estimate",
      guess.guessed == ["E_gpa", "density_g_cm3", "yield_mpa"], guess.guessed)
shapes[0].info = {"pieces": 2, "unjoined_keeps": [1], "not_trimmed": ["avoid"]}
broken = G.alternatives_of(spec, [shapes[0]])[0]
check("a part in pieces, or not trimmed, fails", len(broken.failed) == 2 and not broken.front,
      broken.failed)

section("the time limit")
ticks = iter([0, 0, 10, 10, 2000, 2000])
many = G.shapes_of(G.spec_of(ASK))


@contextlib.contextmanager
def never(*_):
    yield "no kernel here", {}


G.run([{"action": "program", "args": {"code": "x = 1"}}], None, "", G.spec_of(ASK), many, None,
      measure=None, build=never, clock=lambda: next(ticks, 3000))
check("shapes past the limit did not run and the rest say why they failed",
      many[0].ran and many[0].error == "no kernel here" and not many[-1].ran)

section("what the table says")
bare = G.spec_of({**ASK, "materials": [{"name": "mystery", "density_g_cm3": 1}]})
one = G.shapes_of(bare)[0]
one.ran, one.volume_mm3 = True, 1000.0
said = G.table(G.alternatives_of(bare, [one]), [one], bare, 1.0, {})
check("a material without its figures is said to lack them",
      "mystery states no E_gpa, yield_mpa: no stress and displacement" in said, said)
lost = G.shapes_of(G.spec_of(ASK))
for s in lost:
    s.ran, s.error = True, "no body named 'Nope'"
said = G.table([], lost, G.spec_of(ASK), 1.0, {})
check("one reason for every shape is said once, with no stress to explain",
      said.count("Nope") == 1 and "99.9" not in said, said)

raise SystemExit(report(min_checks=32))
