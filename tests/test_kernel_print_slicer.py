"""`simulate("print", slicer=true)` on the REAL kernel with a REAL slicer
(`kernel/athena_kernel/print_check.py`, `print_slicer.py`).

One table-shaped body, a 50 x 10 x 5 mm deck on a 10 x 10 x 20 mm post, lifted off the
origin, sliced by whichever slicer this machine has. No figure is pinned to a number (it
is the slicer's, and changes with its version): what is checked is that they arrive, that
they move the way the settings say (supports make support and more filament, a finer
layer takes longer), that the geometric answer is untouched by asking, and that the
design is not changed. SKIPS when no kernel or no slicer is installed.
"""
import os
import shutil
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

import print_settings  # noqa: E402

found, why = print_settings.slicer.find()
if found is None:
    print(f"SKIP: {why}")
    check("no slicer here, so nothing to run", True)
    raise SystemExit(report(min_checks=1))

from _kernel_harness import K, fresh, ok, run  # noqa: E402

import kernel_client  # noqa: E402
import llm  # noqa: E402
import runtime  # noqa: E402


def ask(**args):
    reply = K.request("measure", query="print", args=args, timeout=300)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


SET = dict(body="Table", layer_mm=0.2, line_width_mm=0.45, perimeters=2, overhang_deg=45,
           infill_pct=15, density_g_cm3=1.24, filament_mm=1.75, nozzle_mm=0.4,
           source="brief: the test's printer")

fresh()
ok('add_body("Table", Part.makeBox(10,10,20,V(300,0,40))'
   '.fuse(Part.makeBox(50,10,5,V(300,0,60))).removeSplitter())')
before = fingerprint()


def body(answer):
    got = answer.get("slicer") or {}
    if not got.get("measured"):
        print("   ", got or answer)
    return got, (got.get("bodies") or {}).get("Table") or {}


section("Time, filament and support, from the slicer")
plain = ask(**SET)
on = ask(slicer=True, supports=True, **SET)
got, row = body(on)
check("it was measured", got.get("measured"), got)
check("by a named slicer and version", any(n in str(got.get("slicer"))
      for n in ("PrusaSlicer", "OrcaSlicer", "BambuStudio")), got.get("slicer"))
check("a print time", row.get("time", {}).get("seconds", 0) > 60, row)
check("a filament length", row.get("filament", {}).get("length_mm", 0) > 500, row)
check("grams, with a density stated", row.get("filament", {}).get("weight", {}).get("g", 0) > 1, row)
support = row.get("support", {})
check("support under the deck, a volume and its grams", support.get("volume_mm3", 0) > 50
      and support.get("g", 0) > 0.05, support)
check("support is part of the filament, not beside it",
      support.get("filament_mm", 1e9) < row.get("filament", {}).get("length_mm", 0))
check("the summary says it", "Slicer: " in on.get("summary", "") and "support" in on["summary"])

section("The settings reach it")
off = ask(slicer=True, supports=False, **SET)
_, bare = body(off)
check("supports off as stated", bare.get("support") == {"measured": True, "on": False}, bare)
check("and it takes less filament", 0 < bare.get("filament", {}).get("length_mm", 0)
      < row.get("filament", {}).get("length_mm", 0))
_, fine = body(ask(slicer=True, supports=False, **{**SET, "layer_mm": 0.1}))
check("a finer layer takes longer", fine.get("time", {}).get("seconds", 0)
      > bare.get("time", {}).get("seconds", 1e9))
check("no setting was overridden", off.get("slicer", {}).get("warnings") == [],
      off.get("slicer", {}).get("warnings"))

section("The geometric check is the same, and the design is as it was")
check("without slicer: true there is no slicer answer", "slicer" not in plain)
check("asking for one changes none of the geometric answers",
      plain.get("answers") and plain.get("answers") == on.get("answers"))
check("the design is unchanged", fingerprint() == before)

section("No layer height")
none = ask(slicer=True, body="Table")
check("both are NOT MEASURED, the slicer naming layer_mm", none.get("measured") is False
      and "layer_mm" in str(none.get("slicer", {}).get("reasons")), none)

section("The project's [print] table reaches the slicer through llm.measure")
project = Path(tempfile.mkdtemp())
(project / "project.toml").write_text(
    '[print]\nsource = "brief: the table"\nlayer_mm = 0.2\ninfill_pct = 15\nsupports = false\n'
    'density_g_cm3 = 1.24\n')
runtime.use_project(str(project))
try:
    with kernel_client.using(K):
        tabled = llm.measure("print", body="Table", slicer=True)
finally:
    runtime.use_project(None)
    shutil.rmtree(project)
got, row = body(tabled)
check("it was sliced with no setting in the call", row.get("filament", {}).get("weight", {})
      .get("measured"), got)
check("  ...at the table's infill, named as the table's", "project.toml [print]" in str(
    got.get("settings_used", {}).get("infill_pct", {}).get("from")), got.get("settings_used"))

raise SystemExit(report(min_checks=17))
