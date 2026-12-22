"""`python3 athena_mcp.py try`: the first-run check (`first_run.py`), run for real.

The command starts the REAL server over stdio in a project folder, as a client
does, builds the bundled sample bracket, declares and checks three items, draws
it, exports it as a STEP through the `export` tool and ends the run. This runs the command itself in a
subprocess with a throwaway HOME (its own kernel settings, nothing of the
person's) and pins what a person is told and what is left on disk:

  * every step says ok, with its time, and the whole check passes in under two
    minutes (the task's bound, on a warm kernel; a cold first start is longer);
  * the design, the picture and a STEP file that is a STEP are where it says;
  * the three items PASS with their numbers (2 through-holes, 60 mm, the wall);
  * a second run in the same folder works, and a folder whose
    `parts/bracket.py` is someone else's is left alone and exits 1.

SKIPS when no kernel is installed.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-first-run-"))
if os.name == "nt":
    TMP = TMP.resolve()       # the runner's TEMP is a short (8.3) name
PROJECT = TMP / "sample"
env = {k: v for k, v in os.environ.items()
       if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
# The kernel is found where it is installed; HOME only moves the settings.
env["AI_CAD_KERNEL"] = str(kernel_client.find_kernel())
env["HOME"] = str(TMP / "home")


def run_try(*extra):
    started = time.monotonic()
    done = subprocess.run([sys.executable, str(ROOT / "athena_mcp.py"), "try",
                           "--project", str(PROJECT), *extra],
                          capture_output=True, text=True, env=env, timeout=600)
    return done.returncode, done.stdout + done.stderr, time.monotonic() - started


section("try: the sample part through the real server")
code, out, took = run_try()
check("it exits 0 and says Done", code == 0 and "Done in" in out, out[-3000:])
for label in ("start the server", "list its tools", "build parts/bracket.py",
              "measure it (check)", "draw it (render)", "write it as a STEP file (export)",
              "end the run and stop the server"):
    check(f"  ok: {label}", re.search(r"ok\s+" + re.escape(label), out) is not None, out[-2000:])
check("  ...each step with its time in seconds",
      len(re.findall(r"\(\d+\.\d s\)", out)) >= 9, out[-2000:])
print(f"   (first run took {took:.0f} s)")

design = PROJECT / "parts" / "bracket.py"
step = PROJECT / "build" / "export" / "parts-bracket.step"
pictures = list((PROJECT / "build").glob("*bracket*.png"))
check("the design file is the bundled sample", design.is_file()
      and 'add_body("Bracket"' in design.read_text())
check("a STEP file is written and is one (ISO-10303-21, a solid in it)",
      step.is_file() and step.read_text(errors="replace").startswith("ISO-10303-21")
      and "MANIFOLD_SOLID_BREP" in step.read_text(errors="replace"), out[-1500:])
check("a picture is written under build/", bool(pictures) and pictures[0].stat().st_size > 1000)
check("  ...and each path is named in what it prints",
      str(design) in out and str(step) in out and str(pictures[0]) in out, out[-1500:])
check("the three items PASS with their numbers",
      "PASS two-holes" in out and "2 through-holes" in out and "PASS length" in out
      and "60.000 mm" in out and "PASS walls" in out, out)

section("again in the same folder, and a folder that is not the sample's")
code, out, took = run_try()
check("a second run works, under two minutes on a warm kernel",
      code == 0 and took < 120, (round(took), out[-1500:]))
print(f"   (second run took {took:.0f} s)")
design.write_text("P = {}\n# someone's own bracket\n")
code, out, _ = run_try()
check("someone's own parts/bracket.py is left alone, said, exit 1",
      code == 1 and "left alone" in out
      and design.read_text() == "P = {}\n# someone's own bracket\n", out)

section("--no-kernel with no kernel says how, and builds nothing")
env_none = {**env, "AI_CAD_KERNEL": str(TMP / "no-such-kernel")}
done = subprocess.run([sys.executable, str(ROOT / "athena_mcp.py"), "try", "--no-kernel",
                       "--project", str(TMP / "other")], capture_output=True, text=True,
                      env=env_none, timeout=120)
check("exit 1, says there is no kernel, writes no project",
      done.returncode == 1 and "no CAD kernel" in done.stdout
      and not (TMP / "other").exists(), done.stdout)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=16))
