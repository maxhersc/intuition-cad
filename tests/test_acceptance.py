"""The acceptance list: declared as numbers, checked against the part, and the
only thing that decides whether `done` may end a run (MAX-44).

Pure functions over dicts, like `test_edit_record`: no model, no CAD. The cases
are the ones the list exists for: the vase that delivered no ribs and ended
`completed`; an item that can be passed by quietly rewriting it; a check that
could not run being counted as one that passed; and a refusal that names the
item and its number rather than saying "something is wrong".
"""

from _harness import check, report, section

import acceptance as A


def body(name="Vase", h=100.0, w=60.0, vol_cm3=150.0, faces=12, holes=0):
    return {"name": name, "volume_cm3": vol_cm3, "is_solid": True,
            "face_count": faces, "through_holes": holes,
            "bounding_box_mm": {"min": [0, 0, 0], "max": [w, w, h]}}


def state(*bodies):
    return {"bodies": list(bodies)}


def item(**kw):
    got, problems = A.normalise_item(kw)
    assert got is not None, problems
    return got


def one(items, st, **kw):
    return {r.id: r for r in A.evaluate(items, st, **kw)}


if True:
    # ═══════════════════════════════════════════════════════════════════════
    section("an item is declared as numbers, or it is refused")
    # ═══════════════════════════════════════════════════════════════════════
    ok, bad = A.normalise_item({"id": "tall", "says": "90-110 mm tall",
                                "kind": "size", "axis": "z", "mm": 100, "tol_mm": 10})
    check("a size with a target and a tolerance becomes a range",
          ok and (ok["lo"], ok["hi"]) == (90.0, 110.0) and not bad)
    check("a tolerance defaults to half a millimetre",
          A.normalise_item({"id": "w", "says": "s", "kind": "size", "axis": "x",
                            "mm": 60})[0]["hi"] == 60.5)
    for what, raw in {
        "no number to check against": {"id": "a", "says": "s", "kind": "size", "axis": "z"},
        "an unknown kind": {"id": "a", "says": "s", "kind": "pretty"},
        "no id": {"says": "s", "kind": "stated"},
        "an id that is the harness's own": {"id": "check", "says": "s", "kind": "stated"},
        "no sentence": {"id": "a", "says": " ", "kind": "stated"},
        "min above max": {"id": "a", "says": "s", "kind": "volume",
                          "min_mm3": 9, "max_mm3": 3},
        "a bad axis": {"id": "a", "says": "s", "kind": "size", "axis": "w", "mm": 5},
        "a clearance with no minimum": {"id": "a", "says": "s", "kind": "clearance",
                                        "a": "Base", "b": "Lid"},
        "a clearance naming one body": {"id": "a", "says": "s", "kind": "clearance",
                                        "a": "Base", "min_mm": 1},
        "a wall of zero": {"id": "a", "says": "s", "kind": "wall", "min_mm": 0},
        "a number that is not one": {"id": "a", "says": "s", "kind": "volume",
                                     "min_mm3": "lots"},
    }.items():
        got, problems = A.normalise_item(raw)
        check(f"refused: {what}", got is None and problems)
    check("a judgement needs no number",
          A.normalise_item({"id": "pretty", "says": "looks like a vase",
                            "kind": "stated"})[0] is not None)
    check("an interference defaults to sharing nothing",
          A.normalise_item({"id": "i", "says": "s", "kind": "interference",
                            "a": "A", "b": "B"})[0]["hi"] == 0.0)

    # ═══════════════════════════════════════════════════════════════════════
    section("the list grows by id, is never trimmed, and a rewrite is reported")
    # ═══════════════════════════════════════════════════════════════════════
    ribs = {"id": "ribs", "says": "eight ribs", "kind": "faces", "min": 40}
    tall = {"id": "tall", "says": "100 mm tall", "kind": "size", "axis": "z",
            "mm": 100, "tol_mm": 2}
    lst, problems, notes = A.merge([], [ribs, tall])
    check("two items make a list", lst and [i["id"] for i in lst] == ["ribs", "tall"])
    again, _, notes = A.merge(lst, [ribs])
    check("the same item again changes nothing and says nothing",
          again == lst and not notes)
    loose, _, notes = A.merge(lst, [{**ribs, "min": 4}])
    loosened = next(i for i in loose if i["id"] == "ribs")
    check("lowering the bar keeps the first ask and counts the revision",
          loosened["revised"] == 1 and "at least 40" in loosened["was"] and notes)
    twice, _, _ = A.merge(loose, [{**ribs, "min": 2}])
    check("a second rewrite still remembers the FIRST ask",
          next(i for i in twice if i["id"] == "ribs")["was"] == loosened["was"]
          and next(i for i in twice if i["id"] == "ribs")["revised"] == 2)
    check("a declaration adds to the list, it does not replace it",
          [i["id"] for i in A.merge(lst, [{"id": "n", "says": "s", "kind": "stated"}])[0]]
          == ["ribs", "tall", "n"])
    # NOTHING IS REFUSED (2026-11-28): refusing the whole call over one item
    # cost a turn in 12 of 20 exp6-7 runs. An item that cannot be measured is
    # kept under its id and says why; a fix to it is not a revision.
    got, problems, notes = A.merge(lst, [ribs, {"id": "x", "says": "s", "kind": "pretty"}])
    x = next((i for i in got if i["id"] == "x"), None)
    check("an item of an unknown kind is KEPT, the rest of the call goes in, and the note says why",
          got and not problems and x and x["kind"] == "stated" and "`kind`" in x["problem"]
          and any("cannot be measured" in n for n in notes), (got, notes))
    res = A.evaluate([x], {"bodies": []})
    check("  ...and reads NOT MEASURED with what is missing",
          res[0].status == A.UNMEASURED and "`kind`" in res[0].measured, res[0].measured)
    mended, _, notes = A.merge(got, [{"id": "x", "says": "s", "kind": "stated"}])
    check("  ...and mending it with the same id is not a revision",
          not next(i for i in mended if i["id"] == "x").get("revised"), mended)
    nonum, _, _ = A.merge([], [{"id": "b", "says": "bodies", "kind": "bodies"}])
    check("an item with no number to check is kept, NOT MEASURED, with what to add",
          nonum[0]["kind"] == "stated" and "number" in nonum[0]["problem"], nonum)
    got, problems, notes = A.merge([], [ribs, {**ribs, "min": 50}])
    check("an id declared twice in one call keeps the last, and says so",
          len(got) == 1 and got[0]["lo"] == 50 and any("twice" in n for n in notes), (got, notes))
    got, _, notes = A.merge([], [{"says": "s", "kind": "stated"}])
    check("an item with no id cannot be kept: it is named in the notes",
          got == [] and any("no usable `id`" in n for n in notes), notes)
    many = [{"id": f"i{n}", "says": "s", "kind": "stated"} for n in range(20)]
    check("a long list is a list: there is no cap", len(A.merge([], many)[0]) == 20)
    check("an empty declaration changes nothing and says so",
          A.merge(lst, [])[0] == lst and A.merge(lst, [])[2])

    # ═══════════════════════════════════════════════════════════════════════
    section("each kind is checked against the state, with the number")
    # ═══════════════════════════════════════════════════════════════════════
    vase = state(body())
    items = [item(id="tall", says="s", kind="size", axis="z", mm=100, tol_mm=2),
             item(id="short", says="s", kind="size", axis="z", mm=50, tol_mm=2),
             item(id="longest", says="s", kind="size", axis="longest", min_mm=99),
             item(id="shortest", says="s", kind="size", axis="shortest", mm=60, tol_mm=1),
             item(id="vol", says="s", kind="volume", min_mm3=149000, max_mm3=151000),
             item(id="vol-low", says="s", kind="volume", max_mm3=1000),
             item(id="one", says="s", kind="bodies", count=1),
             item(id="two", says="s", kind="bodies", count=2),
             item(id="faces", says="s", kind="faces", min=12),
             item(id="more-faces", says="s", kind="faces", min=40),
             item(id="holes", says="s", kind="through_holes", count=0),
             item(id="named", says="s", kind="size", axis="x", mm=60, body="Vase"),
             item(id="ghost", says="s", kind="size", axis="x", mm=60, body="Ghost")]
    r = one(items, vase)
    for ident, want in {"tall": A.PASS, "short": A.FAIL, "longest": A.PASS,
                        "shortest": A.PASS, "vol": A.PASS, "vol-low": A.FAIL,
                        "one": A.PASS, "two": A.FAIL, "faces": A.PASS,
                        "more-faces": A.FAIL, "holes": A.PASS, "named": A.PASS,
                        "ghost": A.FAIL}.items():
        check(f"{ident} is {want} ({r[ident].measured})", r[ident].status == want)
    check("a failure carries the number it measured",
          "100.000 mm" in r["short"].measured and "150000.0 mm3" in r["vol-low"].measured)
    check("a body that is not there fails and names the ones that are",
          "Ghost" in r["ghost"].measured and "Vase" in r["ghost"].measured)
    check("nothing built fails every size rather than passing silently",
          one([items[0]], state())["tall"].status == A.FAIL)
    two = state(body("Base", w=40, h=20, vol_cm3=10), body("Lid", w=40, h=10, vol_cm3=4))
    r2 = one([item(id="all", says="s", kind="size", axis="z", min_mm=20, max_mm=20.01),
              item(id="n", says="s", kind="bodies", count=2),
              item(id="v", says="s", kind="volume", min_mm3=13999, max_mm3=14001)], two)
    check("with no body named an item is about the whole part",
          all(x.status == A.PASS for x in r2.values()))
    sliver = state(body("Base"), body("Chip", vol_cm3=0.00001))
    check("a sliver does not count as a body when the item says so",
          one([item(id="n", says="s", kind="bodies", count=1,
                    min_volume_mm3=1)], sliver)["n"].status == A.PASS)
    unknown = state({**body(), "through_holes": None})
    check("a state that does not count holes is NOT MEASURED, not zero",
          one([item(id="h", says="s", kind="through_holes", count=0)],
              unknown)["h"].status == A.UNMEASURED)
    check("a body the state could not measure is skipped, not read as zero",
          one([item(id="n", says="s", kind="bodies", count=1)],
              state(body(), {"name": "Bad", "error": "x"}))["n"].status == A.PASS)

    # ═══════════════════════════════════════════════════════════════════════
    section("fit: a placed library part, measured by the kernel's `fit`")
    # ═══════════════════════════════════════════════════════════════════════
    for what, raw in {
        "a fit naming no body": {"id": "f", "says": "s", "kind": "fit"},
        "an engagement of zero": {"id": "f", "says": "s", "kind": "fit", "body": "Base",
                                  "min_engagement_mm": 0},
        "a clearance that is not a number": {"id": "f", "says": "s", "kind": "fit", "body": "Base",
                                             "min_clearance_mm": "some"},
    }.items():
        got, problems = A.normalise_item(raw)
        check(f"refused: {what}", got is None and problems)
    fit_item = item(id="f", says="the screw seats", kind="fit", body="Base",
                    min_engagement_mm=4, min_clearance_mm=0.2)
    check("a fit keeps its two minimums", fit_item["min_engagement_mm"] == 4.0
          and fit_item["min_clearance_mm"] == 0.2 and A.describe(fit_item) ==
          "fit of Base: no overlap, 4 mm in its hole, 0.2 mm clear", A.describe(fit_item))
    fit_asked = []

    def fitter(query, **args):
        fit_asked.append((query, args))
        return {"fits": False, "summary": "Base overlaps Lid by 3.000 mm3"}

    r = one([fit_item], two, measure=fitter)
    check("a fit the kernel says does not fit FAILS, with the kernel's own sentence",
          r["f"].status == A.FAIL and "overlaps Lid by 3.000 mm3" in r["f"].measured, r["f"].measured)
    check("  the body and both minimums are what the kernel is asked",
          fit_asked == [("fit", {"body": "Base", "min_engagement_mm": 4.0, "min_clearance_mm": 0.2})], fit_asked)
    check("a fit the kernel says holds PASSES",
          one([fit_item], two, measure=lambda q, **a: {"fits": True, "summary": "ok"})["f"].status == A.PASS)
    fit_asked.clear()
    one([item(id="g", says="s", kind="fit", body="Base")], two,
        measure=lambda q, **a: fit_asked.append(a) or {"fits": True, "summary": ""})
    check("a fit asked for no minimums sends none", fit_asked == [{"body": "Base"}], fit_asked)
    check("a fit on a body the part does not have fails before the kernel is asked",
          one([item(id="g", says="s", kind="fit", body="Ghost")], two, measure=fitter)["g"].status == A.FAIL)
    check("without a measure a fit is NOT CHECKED, the cheap pass",
          one([fit_item], two)["f"].status == A.UNCHECKED)

    def cannot(q, **a):
        raise A.Unavailable("Intuition CAD's own CAD is needed to measure this")
    check("on Fusion, which has no `fit`, it is NOT MEASURED, never a pass",
          one([fit_item], two, measure=cannot)["f"].status == A.UNMEASURED)
    merged, _, notes = A.merge([fit_item], [{**fit_item, "min_engagement_mm": 2}])
    check("loosening the engagement is a revision, reported with what it first said",
          merged[0].get("revised") == 1 and notes, merged)

    # ═══════════════════════════════════════════════════════════════════════
    section("geometry kinds ask the kernel, and say so when they cannot")
    # ═══════════════════════════════════════════════════════════════════════
    asked = []

    def kernel(query, **args):
        asked.append((query, args))
        return {"clearance": {"verdict": "clear", "gap_mm": 0.4},
                "interference": {"total_volume_mm3": 0.0, "interfering": False},
                "wall_thickness": {"min_mm": 1.2, "complete": True}}[query]

    geo = [item(id="gap", says="s", kind="clearance", a="Base", b="Lid", min_mm=0.3),
           item(id="gap-big", says="s", kind="clearance", a="Base", b="Lid", min_mm=1),
           item(id="over", says="s", kind="interference", a="Base", b="Lid"),
           item(id="wall", says="s", kind="wall", min_mm=1.6),
           item(id="wall-ok", says="s", kind="wall", min_mm=1.0, body="Base")]
    r = one(geo, two, measure=kernel)
    check("clearance, interference and wall are decided by the measurement",
          (r["gap"].status, r["gap-big"].status, r["over"].status,
           r["wall"].status, r["wall-ok"].status)
          == (A.PASS, A.FAIL, A.PASS, A.FAIL, A.PASS))
    check("the wall number is the kernel's", "1.200 mm" in r["wall"].measured)
    check("a named body is passed to the wall measurement",
          ("wall_thickness", {"body": "Base"}) in asked)
    r = one(geo, two)
    check("without a measure they are NOT CHECKED, the cheap pass",
          all(r[i["id"]].status == A.UNCHECKED for i in geo))
    check("touching bodies have no clearance at all",
          one(geo[:1], two, measure=lambda q, **a: {"verdict": "touching"})["gap"].status
          == A.FAIL)

    def no_kernel(q, **a):
        raise A.Unavailable("Intuition CAD's own CAD is needed to measure this")
    check("a measurement that cannot be made is NOT MEASURED, never a pass",
          one(geo, two, measure=no_kernel)["gap"].status == A.UNMEASURED)

    def refuses(q, **a):
        raise RuntimeError("there is no body 'Lid'")
    check("a measurement the kernel refuses is a failure with its sentence",
          "no body 'Lid'" in one(geo[:1], two, measure=refuses)["gap"].measured
          and one(geo[:1], two, measure=refuses)["gap"].status == A.FAIL)
    check("an unnamed body is caught before the kernel is asked",
          one([item(id="g", says="s", kind="clearance", a="Base", b="Nope", min_mm=1)],
              two, measure=kernel)["g"].status == A.FAIL)
    cut = lambda thin: (lambda q, **a: {"min_mm": thin, "complete": False,  # noqa: E731
                                        "cut_short": ["GearA"]})
    got = one(geo[3:4], two, measure=cut(2.0))["wall"]
    check("a wall sample CUT SHORT that is thick enough so far is NOT MEASURED, never passed, and names what was cut",
          got.status == A.UNMEASURED and "GearA" in got.measured, got)
    got = one(geo[3:4], two, measure=cut(1.0))["wall"]
    check("  ...and one already thinner than the minimum FAILS (a sample never reads thinner)",
          got.status == A.FAIL and "1.000 mm" in got.measured, got)
    many = lambda q, **a: {"min_mm": 1.0, "body": "Mid", "complete": True,  # noqa: E731
                           "bodies": [{"body": "Base", "min_mm": 3.0},
                                      {"body": "Mid", "min_mm": 1.0}],
                           "skipped_library": ["Screw0"]}
    got = one(geo[3:4], two, measure=many)["wall"]
    check("a wall over several bodies names the thinnest one, each body's wall and what was left out",
          got.status == A.FAIL and "on Mid" in got.measured and "Base 3.000" in got.measured
          and "Screw0" in got.measured, got.measured)
    check("a wall the kernel cannot find is NOT MEASURED",
          one(geo[3:4], two, measure=lambda q, **a: {"min_mm": None})["wall"].status
          == A.UNMEASURED)

    # ═══════════════════════════════════════════════════════════════════════
    section("the harness's own item: no blocking finding")
    # ═══════════════════════════════════════════════════════════════════════
    r = one([], vase, blocking=["D4: the wall is too thin"])
    check("a blocking finding fails the harness's item with its text",
          r[A.CHECK_ID].status == A.FAIL and "too thin" in r[A.CHECK_ID].measured)
    check("no blocking finding passes it",
          one([], vase, blocking=[])[A.CHECK_ID].status == A.PASS)
    findings = [f"D{i}: " + "a long finding " * 20 + f"END{i}" for i in range(5)]
    r = one([], vase, blocking=findings)[A.CHECK_ID].measured
    check("EVERY blocking finding is in the item, whole (FULL_ANSWERS.md §1: the first "
          "3, each cut to 140 characters, before)",
          r.startswith("5 blocking: ") and all(f"END{i}" in r for i in range(5)), r)
    long_says = "the lid " + "really " * 60 + "closes"
    check("an item's `says` is kept whole, and a kept-as-is item's problem too",
          item(id="lid", says=long_says, kind="bodies", count=1)["says"] == long_says
          and A._kept_as_is({"id": "odd", "says": long_says}, ["p" * 600])["problem"] == "p" * 600)
    check("left out when the caller has no findings to give",
          A.CHECK_ID not in one([], vase))

    # ═══════════════════════════════════════════════════════════════════════
    section("done: refused with the numbers, or passed, or given up in words")
    # ═══════════════════════════════════════════════════════════════════════
    mine = [item(id="ribs", says="eight ribs", kind="faces", min=40),
            item(id="tall", says="100 mm tall", kind="size", axis="z", mm=100, tol_mm=2),
            item(id="pretty", says="looks like a vase", kind="stated")]
    res = A.evaluate(mine, vase, blocking=[])
    text = A.refusal(res, [])
    check("the vase: no ribs, so done is refused", text.startswith("`done` REFUSED"))
    check("the refusal names the failing item and its number",
          "ribs" in text and "12 faces" in text and "eight ribs" in text)
    check("it does not name what passed", "tall" not in text)
    check("and does not count a judgement as failing", "pretty" not in text)
    given, problems = A.parse_give_up([{"id": "ribs",
                                        "why": "the kernel cannot sweep a rib along the curve"}])
    check("giving an item up, with a reason, lets done through",
          not problems and A.refusal(res, given) == "")
    settled = A.settle(res, given)
    check("a given-up item is reported as given up, with the reason",
          next(r for r in settled if r.id == "ribs").status == A.GIVEN_UP
          and "sweep a rib" in next(r for r in settled if r.id == "ribs").why)
    check("a reason of a few letters is not a reason",
          A.parse_give_up([{"id": "ribs", "why": "hard"}])[1])
    check("a give-up with no id is refused", A.parse_give_up([{"why": "x" * 20}])[1])
    check("a give_up that is not a list is refused", A.parse_give_up("ribs")[1])
    check("an id not on the list cannot be given up",
          "not an item" in A.refusal(res, [{"id": "ghost", "why": "x" * 20}]))
    check("giving up the wrong item does not free the failing one",
          "ribs" in A.refusal(res, [{"id": "tall", "why": "x" * 20}]))
    good = A.evaluate([item(id="ribs", says="s", kind="faces", min=10)], vase, blocking=[])
    check("everything passing is allowed through", A.refusal(good, []) == "")
    check("a judgement alone never blocks done",
          A.refusal(A.evaluate([mine[2]], vase, blocking=[]), []) == "")
    check("a check that could not run never blocks done",
          A.refusal(A.evaluate(geo, two, measure=no_kernel, blocking=[]), []) == "")

    # ═══════════════════════════════════════════════════════════════════════
    section("how the run ends, and what the summary says")
    # ═══════════════════════════════════════════════════════════════════════
    check("all met: completed",
          A.ended_word(good, finished=True, built=True) == "completed")
    check("an item given up: not done, with the count",
          A.ended_word(settled, finished=True, built=True)
          == "not done (1 acceptance item not met)")
    check("built but never said done: not done",
          A.ended_word(good, finished=False, built=True).startswith("not done"))
    check("a turn that built nothing and said nothing is not 'not done'",
          A.ended_word([], finished=False, built=False) == "completed")
    check("a judgement left unmeasured does not make the run not done",
          A.ended_word(A.evaluate([mine[2]], vase, blocking=[]),
                       finished=True, built=True) == "completed")
    block = A.report(mine, settled)
    check("the report counts each outcome",
          "3 items" in block.splitlines()[0] or "4 items" in block.splitlines()[0])
    check("it prints GIVEN UP with the reason, PASS, and NOT MEASURED",
          "GIVEN UP ribs" in block and "sweep a rib" in block
          and "PASS tall" in block and "NOT MEASURED pretty" in block)
    revised_items, _, _ = A.merge(A.merge([], [ribs])[0], [{**ribs, "min": 2}])
    rep = A.report(revised_items, A.evaluate(revised_items, vase))
    check("a rewritten item is reported as revised, with the first ask",
          "REVISED 1x" in rep and "at least 40" in rep)
    check("the digest names the failing item and what is not measured yet",
          "failing: ribs (12 faces)" in A.digest(res) and "pretty" in A.digest(res))
    check("an empty list reports nothing", A.report([], []) == "" and A.digest([]) == "")
    section("a question offered with choices")
    import pipeline as P
    check("two to six distinct short choices are kept, else the question is open",
          P.clean_options(["a", " b ", "a", ""]) == ["a", "b"]
          and P.clean_options(["only"]) == [] and P.clean_options("x") == []
          and len(P.clean_options([str(n) for n in range(10)])) == 6)
raise SystemExit(report(min_checks=100))
