"""The postconditions a guarded script declares (MAX-45): arithmetic over the
before/after snapshots the kernel takes. `guard.py` imports nothing of FreeCAD,
so this runs on every machine; `test_kernel_script` drives it in the real kernel.

The cases are the silent failures the kernel has been measured to have: a
shell that returns the solid unchanged (the volume does not fall), a fillet
that returns an invalid solid, a cut that splits a body in two, a hole that
a later fuse quietly fills, and a script that deletes a body it was only meant
to change.
"""
import importlib.util

from _harness import ROOT, check, report, section

# Loaded by path, not imported: the kernel is a separate program (its own
# Python, started by `kernel_client`), and Intuition CAD's side never imports it.
# `guard.py` needs nothing of FreeCAD, so it loads anywhere.
_spec = importlib.util.spec_from_file_location(
    "athena_guard", ROOT / "kernel" / "athena_kernel" / "guard.py")
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)


def snap(volume=1000.0, valid=True, lumps=1, holes=0, box=(0, 0, 0, 10, 10, 10),
         key=None):
    return {"volume": volume, "valid": valid, "lumps": lumps, "holes": holes,
            "bbox": list(box), "key": key if key is not None else (volume, holes, lumps)}


def design(**bodies):
    return {n: snap(**s) for n, s in bodies.items()}


def run(before, after, **expect):
    parsed, problems = G.parse(expect)
    assert parsed is not None, problems
    return G.verify(before, after, parsed)


if True:
    # ═══════════════════════════════════════════════════════════════════════
    section("a declaration is read, or refused with the sentence to fix it")
    # ═══════════════════════════════════════════════════════════════════════
    for what, raw in {
        "not an object": "grow",
        "an unknown postcondition": {"colour": "red"},
        "a volume direction that is not one": {"volume": "bigger"},
        "a volume bound that is not a number": {"volume": {"change": "any", "min_mm3": "x"}},
        "a body count that is a fraction": {"bodies": {"count": 1.5}},
        "a bbox with no body": {"bbox": [{"x": [1, 2]}]},
        "a bbox with no extent": {"bbox": [{"body": "A"}]},
        "an extent range the wrong way round": {"bbox": [{"body": "A", "x": [9, 1]}]},
        "a range with a missing end": {"bbox": [{"body": "A", "x": [1]}]},
        "an openings word that is not one": {"openings": "more"},
        "a lump count of zero": {"lumps": {"count": 0}},
    }.items():
        got, problems = G.parse(raw)
        check(f"refused: {what}", got is None and problems, str(problems))
    got, problems = G.parse({"volume": "decrease", "bodies": 2,
                             "lumps": 1, "openings": "added",
                             "bbox": {"body": "A", "z": [None, 50]}})
    check("the short forms are read",
          not problems and got["volume"] == {"change": "decrease"}
          and got["bodies"] == {"count": 2} and got["lumps"] == {"count": 1}
          and got["openings"] == {"change": "added"}
          and got["bbox"] == [{"body": "A", "z": [None, 50.0]}], str((got, problems)))
    check("nothing declared is a valid declaration (only the frame applies)",
          G.parse({})[0] == {})

    # ═══════════════════════════════════════════════════════════════════════
    section("volume: the declared direction, with the numbers")
    # ═══════════════════════════════════════════════════════════════════════
    base = design(A=dict(volume=1000.0))
    grew = design(A=dict(volume=1200.0, key="g"))
    shrank = design(A=dict(volume=800.0, key="s"))
    same = design(A=dict(volume=1000.0, key="m"))
    for what, after, declared, ok in (
        ("a cut that removed material", shrank, "decrease", True),
        ("a boss that added material", grew, "increase", True),
        ("a move that kept the volume", same, "same", True),
        ("anything at all", grew, "any", True),
        ("a shell that returned the solid unchanged", same, "decrease", False),
        ("a cut that added material", grew, "decrease", False),
        ("a boss that removed material", shrank, "increase", False),
        ("a move that changed the volume", shrank, "same", False),
    ):
        bad, measured = run(base, after, volume=declared)
        check(f"{what}, declared {declared}: {'holds' if ok else 'violated'}",
              (not bad) == ok, str(bad))
    bad, _ = run(base, same, volume="decrease")
    check("a violation carries the declared direction and both numbers",
          "declared a decrease" in bad[0] and "+0.000" in bad[0] and "1000.000 -> 1000.000" in bad[0],
          str(bad))
    bad, measured = run(base, shrank, volume={"change": "decrease", "min_delta_mm3": -300})
    check("a floor on how much it may change is held to",
          not bad and measured["volume_mm3"]["delta"] == -200.0, str((bad, measured)))
    check("  ...and a change past it is a violation",
          run(base, shrank, volume={"change": "decrease", "min_delta_mm3": -100})[0])
    check("  ...a ceiling on how much material may be added",
          run(base, grew, volume={"change": "increase", "max_delta_mm3": 100})[0]
          and not run(base, grew, volume={"change": "increase", "max_delta_mm3": 250})[0])
    check("an absolute range for the body's final volume",
          not run(base, shrank, volume={"change": "any", "body": "A",
                                        "min_mm3": 700, "max_mm3": 900})[0]
          and run(base, shrank, volume={"change": "any", "body": "A", "min_mm3": 850})[0])
    check("a volume declared on a body that is not there is a violation naming the bodies",
          "no body 'Z'" in run(base, grew, volume={"change": "any", "body": "Z"})[0][0])
    two_before = design(A=dict(volume=1000.0), B=dict(volume=500.0))
    two_after = design(A=dict(volume=1000.0), B=dict(volume=400.0, key="b"))
    check("a volume declared for one body ignores the others",
          not run(two_before, two_after, volume={"change": "decrease", "body": "B"})[0]
          and run(two_before, two_after, volume={"change": "same", "body": "A"})[0] == [])
    check("  ...and the design total is the default",
          not run(two_before, two_after, volume="decrease")[0])
    tiny = design(A=dict(volume=1000.0000004, key="t"))
    check("a change inside the rounding slack reads as no change",
          not run(base, tiny, volume="same")[0] and run(base, tiny, volume="decrease")[0])

    # ═══════════════════════════════════════════════════════════════════════
    section("valid: a touched body must be a valid solid, always")
    # ═══════════════════════════════════════════════════════════════════════
    broken = design(A=dict(volume=900.0, valid=False, key="x"))
    bad, _ = run(base, broken, volume="any")
    check("an invalid solid after the script is a violation with its volume",
          bad and bad[0].startswith("valid:") and "900.000" in bad[0], str(bad))
    check("a volume of zero is not a solid",
          run(base, design(A=dict(volume=0.0, key="z")), volume="any")[0])
    already = design(A=dict(volume=1000.0, valid=False))
    check("an invalid body the script did not touch is not the script's fault",
          not run(already, design(A=dict(volume=1000.0, valid=False))
                  , volume="same")[0])
    check("  ...but touching it and leaving it invalid is",
          run(already, design(A=dict(volume=1000.0, valid=False, key="t2")),
              volume="any")[0])

    # ═══════════════════════════════════════════════════════════════════════
    section("bodies: the declared count, else the same number")
    # ═══════════════════════════════════════════════════════════════════════
    one = design(A=dict(volume=1000.0))
    split = design(A=dict(volume=1000.0), B=dict(volume=50.0, key="new"))
    bad, _ = run(one, split, volume="any")
    check("a body the script was not declared to add is a violation naming it",
          bad and "went from 1 to 2" in bad[0] and "new: B" in bad[0], str(bad))
    check("  ...and is fine once declared as a count, a delta or a range",
          not run(one, split, volume="any", bodies=2)[0]
          and not run(one, split, volume="any", bodies={"delta": 1})[0]
          and not run(one, split, volume="any", bodies={"min": 2, "max": 3})[0])
    check("a wrong declared count says what was found",
          "declared 3, found 2" in run(one, split, volume="any", bodies=3)[0][0])
    check("a wrong delta, a floor and a ceiling are each violations",
          run(one, split, volume="any", bodies={"delta": 2})[0]
          and run(one, split, volume="any", bodies={"min": 3})[0]
          and run(one, split, volume="any", bodies={"max": 1})[0])
    gone = design()
    bad, _ = run(one, gone, volume="any")
    check("a body deleted without saying so is a violation naming it",
          bad and "gone: A" in bad[0], str(bad))

    # ═══════════════════════════════════════════════════════════════════════
    section("lumps and openings: what was not declared must not change")
    # ═══════════════════════════════════════════════════════════════════════
    cut_in_two = design(A=dict(volume=900.0, lumps=2, key="c"))
    bad, _ = run(base, cut_in_two, volume="decrease")
    check("a cut that splits a body is a violation with both counts",
          bad and "1 to 2 disjoint pieces" in bad[0], str(bad))
    check("  ...unless two pieces were declared",
          not run(base, cut_in_two, volume="decrease", lumps={"count": 2})[0])
    check("  ...and a declared count that is not what was found is a violation",
          "declared 3 piece(s), found 2" in
          run(base, cut_in_two, volume="decrease", lumps={"count": 3})[0][0])
    check("a new body in two pieces is a violation too",
          run(one, design(A=dict(volume=1000.0), N=dict(lumps=2, key="n")),
              volume="any", bodies=2)[0])
    holed = design(A=dict(volume=1000.0, holes=4))
    plugged = design(A=dict(volume=1100.0, holes=3, key="p"))
    bad, _ = run(holed, plugged, volume="increase")
    check("a hole closed by a script that did not say so is a violation",
          bad and "4 -> 3" in bad[0] and "lost" in bad[0], str(bad))
    check("  ...fine when it said so",
          not run(holed, plugged, volume="increase", openings="lost")[0])
    drilled = design(A=dict(volume=950.0, holes=5, key="d"))
    check("a hole added without saying so is a violation; declared, it is fine",
          run(holed, drilled, volume="decrease")[0]
          and not run(holed, drilled, volume="decrease", openings="added")[0])
    check("'any' turns the opening check off",
          not run(holed, plugged, volume="increase", openings="any")[0])
    check("a declared 'added' that did not happen is a violation",
          run(holed, design(A=dict(volume=900.0, holes=4, key="q")),
              volume="decrease", openings="added")[0])
    check("openings are only compared for bodies that were there before",
          not run(one, design(A=dict(volume=1000.0), N=dict(holes=3, key="n")),
                  volume="any", bodies=2)[0])
    check("a state that does not count holes is skipped, not read as zero",
          not run(design(A=dict(volume=1000.0, holes=None)),
                  design(A=dict(volume=900.0, holes=None, key="k")), volume="decrease")[0])

    # ═══════════════════════════════════════════════════════════════════════
    section("bbox: a body's extents against the declared ranges")
    # ═══════════════════════════════════════════════════════════════════════
    tall = design(A=dict(volume=1000.0, key="h", box=(0, 0, 0, 10, 10, 40)))
    bad, measured = run(base, tall, volume="any",
                        bbox=[{"body": "A", "z": [None, 25]}])
    check("a body taller than declared is a violation with its extent",
          bad and "z extent is 40.000 mm" in bad[0]
          and measured["extents_mm"]["A"] == [10.0, 10.0, 40.0], str((bad, measured)))
    check("inside the range holds, on every axis given",
          not run(base, tall, volume="any",
                  bbox=[{"body": "A", "x": [9.5, 10.5], "z": [39, 41]}])[0])
    check("a range that is open at one end holds from the other",
          not run(base, tall, volume="any", bbox=[{"body": "A", "z": [30, None]}])[0])
    check("a body SHORTER than declared is a violation with its extent",
          "x extent is 10.000 mm, declared 12 to -" in
          run(base, tall, volume="any", bbox=[{"body": "A", "x": [12, None]}])[0][0])
    check("a bbox for a body that is not there is a violation",
          "no body 'Q'" in run(base, tall, volume="any",
                               bbox=[{"body": "Q", "z": [0, 1]}])[0][0])
    check("a rounding hair outside the range is inside it",
          not run(base, tall, volume="any",
                  bbox=[{"body": "A", "z": [None, 39.999]}])[0])

    # ═══════════════════════════════════════════════════════════════════════
    section("several violations are all reported, in one refusal")
    # ═══════════════════════════════════════════════════════════════════════
    bad, _ = run(base, design(A=dict(volume=1200.0, lumps=3, valid=False, key="w")),
                 volume="decrease")
    check("invalid, wrong direction and split are each named",
          len(bad) == 3 and {b.split(":")[0] for b in bad} == {"valid", "volume", "lumps"},
          str(bad))
    check("nothing violated returns an empty list and the measured numbers",
          run(base, shrank, volume="decrease")[0] == []
          and run(base, shrank, volume="decrease")[1]["volume_mm3"]["after"] == 800.0)

raise SystemExit(report(min_checks=58))
