"""`held` stopped by its time limit, on the real kernel: what was measured is
reported, what was not is named, and nothing untested reads as held.

No wall clock: the kernel's clock is replaced by one that counts its own
readings, so `time_limit_s=N` stops the query at the N-th thing it would have
measured, the same place every run. Every N from nothing to the whole query is
tried and held against the full answer.
SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"      # the script below replaces the clock
os.environ["AI_CAD_RESULT_CACHE"] = "off"       # a kept answer would be read, not measured

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-held-limit-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL

#: A servo in a housing under a screwed lid (so the take-apart has two rounds
#: and the servo, tried first, is blocked until the lid is off), and an arm on
#: a pivot that only touches what it turns on.
DESIGN = '''
add_body("Housing", Part.makeBox(40, 30, 24).cut(Part.makeBox(23, 12.5, 24, V(8, 8, 1.5))))
add_body("Peg", Part.makeBox(23, 12.5, 6, V(8, 8, 1.5)))
lid = Part.makeBox(40, 30, 3, V(0, 0, 24))
for x in (4, 36):
    lid = lid.cut(Part.makeCylinder(1.7, 3, V(x, 15, 24)))
add_body("Lid", lid)
for i, x in enumerate((4, 36)):
    add_body(f"Screw{i}", library_part("iso-4762-m3", length_mm=10).at((x, 15, 27)))
add_body("Arm", Part.makeBox(30, 10, 4, V(5, 0, 27)))
make_part("Base", ["Housing", "Peg", "Lid", "Screw0", "Screw1"], grounded=True)
make_part("Upper", ["Arm"])
joint("pivot", moving="Upper", fixed="Base", kind="revolute", origin=(5, 5, 30), axis="+Z", range=(-90, 90))
'''


def script(code):
    r = llm.run_script_in_fusion(code)
    if r.get("status") != "success":
        print("SCRIPT FAILED:", (r.get("error") or "")[-600:])
    return r


def held(**args):
    try:
        return llm.measure("held", **args), ""
    except llm.PipelineError as exc:
        return None, str(exc)


section("the whole answer")
check("the design builds", script(pr.script_for(DESIGN)).get("status") == "success")
full, err = held()
check("measured to the end: nothing is left out",
      full and full["not_measured"] == [] and full["cut_short"] == [], full or err)
check("  ...the peg, the smaller, is tried before the lid, blocked, and comes out after it",
      full and [(o["bodies"][0], o["out"]) for o in full["apart"]["order"]][:3]
      == [("Arm", "+z"), ("Lid", "+z"), ("Peg", "+z")], full and full["apart"])
_, err = held(time_limit_s=-1)
check("a limit below 0 is refused in words", "time_limit_s is between" in err, err)
_, err = held(time_limit_s="soon")
check("  ...and one that is not a number", "number of seconds" in err, err)

section("stopped at each place in turn")
script("import itertools\nfrom athena_kernel import held\n"
       "held._clock = itertools.count().__next__\n")
LOOSE = {x["id"] for x in full["loose"]}
FREE = {p["id"]: p["free"] for p in full["pieces"]}
JOINTS = {j["joint"]: j["free"] for j in full["joints"]}
bad, cuts, partial_found, slides_done_apart_not = [], 0, 0, 0
for n in range(600):
    got, err = held(time_limit_s=n)
    if got is None:
        bad.append((n, err))
        break
    if not got["not_measured"]:
        break
    cuts += 1
    missed = {x["id"] for x in got["not_measured"]}
    rows = {p["id"]: p["free"] for p in got["pieces"]}
    rows.update({j["joint"]: j["free"] for j in got["joints"]})
    truth = {**FREE, **JOINTS}
    partial_found += bool(got["loose"])
    slides_done_apart_not += missed == {"apart"}
    if got["ok"] is True:
        bad.append((n, "ok True with something not measured"))
    if not {x["id"] for x in got["loose"]} <= LOOSE:
        bad.append((n, "a loose finding the full answer does not have", got["loose"]))
    for ident, free in truth.items():
        said = rows.get(ident)
        if said is None and ident not in missed:
            bad.append((n, ident, "neither measured nor named"))
        elif said is not None and not (set(said) <= set(free) if ident in missed or said else said == free):
            bad.append((n, ident, said, free))
    if any(ident not in got["summary"] for ident in missed - {"apart"}):
        bad.append((n, "the summary does not name", missed))
    if "apart" in missed and (got["apart"]["ok"] is not None or got["apart"]["sealed"]
                              or "NOT MEASURED" not in got["summary"]):
        bad.append((n, "apart", got["apart"]))
    if n == 0:
        check("no time at all: every piece, joint and the take-apart is named",
              missed == set(truth) | {"apart"} and got["ok"] is None, got)
check("no cut reports held, sealed or loose what the full answer does not", not bad, bad[:5])
check("the limit cut the query at many places", cuts > 20, cuts)
check("  ...some cuts reported loose pieces already found", partial_found > 0, partial_found)
check("  ...some had every slide test and only the take-apart unfinished",
      slides_done_apart_not > 0, slides_done_apart_not)
got, err = held(time_limit_s=600)
check("with room to finish it is the full answer again",
      got and {k: v for k, v in got.items() if k != "kept"}
      == {k: v for k, v in full.items() if k != "kept"}, got or err)

section("fewer than two bodies in parts")
script("import time\nfrom athena_kernel import held\nheld._clock = time.monotonic\n")
script(pr.script_for('add_body("A", Part.makeBox(10, 10, 10))\n'
                     'add_body("B", Part.makeBox(10, 10, 10, V(20, 0, 0)))\n'))
got, err = held(time_limit_s=0)
check("the take-apart alone is cut: not ok, and named",
      got and got["ok"] is None and [x["id"] for x in got["not_measured"]] == ["apart"], got or err)

KERNEL.stop()
raise SystemExit(report(min_checks=12))
