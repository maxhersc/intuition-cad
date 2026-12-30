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
      "space=" not in text and "clear_holes=True" in text and "body('Wall')" in text, text)
alt = G.Alternative(1, shapes[0], PETG)
code = "add_body('Wall', 1)\nadd_body('Tip', 2)\nadd_body('Clear', 3)\n"
check("the file it writes leaves only the part", all(
    f"remove_body('{n}')" in G.file_text(code, spec, alt) for n in ("Wall", "Tip", "Clear")))

section("what reads as measured")
for s in shapes:
    s.ran, s.volume_mm3, s.info = True, 100_000 * s.volume, {"pieces": 1, "unjoined_keeps": []}
solved = {"measured": True, "max_displacement_mm": 1.0,
          "peak_away_from_constraints": {"von_mises_mpa": 10.0}}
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

raise SystemExit(report(min_checks=16))
