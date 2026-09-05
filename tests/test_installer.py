"""The add-in installer — a destructive operation, so it must be inspectable.

install_action_runner_addin.py rmtree's the installed add-in directory and
repoints project_path.txt at whichever checkout it runs from. Both are easy to
do by accident and neither was previewable: there was no way to see what it
would change without changing it, and nothing reported what was being replaced.
Run it from a worktree and Fusion silently starts driving that worktree.

That is not hypothetical — it happened while inspecting the installer's output
during this work, and the previous install was overwritten with no record of it.
So --dry-run has to be genuinely inert, and the run has to say what it is
replacing.

Everything here runs against a fake HOME, so no real Fusion install is touched.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

INSTALLER = ROOT / "install_action_runner_addin.py"
ADDIN_REL = Path("Library/Application Support/Autodesk/Autodesk Fusion"
                 "/API/AddIns/ai_CAD_action_runner")

_spec = importlib.util.spec_from_file_location("install_action_runner_addin", INSTALLER)
installer_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(installer_module)


def run(home: Path, *args):
    """Run the installer with HOME redirected, so nothing real is touched."""
    proc = subprocess.run([sys.executable, str(INSTALLER), *args],
                          capture_output=True, text=True,
                          env={**os.environ, "HOME": str(home)})
    return proc.returncode, proc.stdout + proc.stderr


section("--dry-run changes nothing")
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    code, out = run(home, "--dry-run")
    check("dry run exits cleanly", code == 0, f"exit {code}")
    check("  ...says it would delete and replace", "would delete and replace" in out)
    check("  ...states nothing was changed", "nothing was changed" in out)
    check("  ...and no add-in directory was created",
          not (home / ADDIN_REL).exists())
    check("  ...nor anything at all under the fake HOME",
          not any(home.iterdir()), f"{[p.name for p in home.iterdir()]}")

section("a real run does install, and reports honestly")
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    code, out = run(home)
    check("install exits cleanly", code == 0, f"exit {code}")
    dest = home / ADDIN_REL
    check("the add-in directory now exists", dest.exists())
    check("  ...containing the add-in module",
          (dest / "ai_CAD_action_runner.py").exists())
    check("  ...and project_path.txt naming this checkout",
          (dest / "project_path.txt").read_text().strip() == str(ROOT)
          if (dest / "project_path.txt").exists() else False)
    check("  ...with no __pycache__ copied in", not (dest / "__pycache__").exists())
    # No Fusion exists under a fake HOME, so the path is a guess and it must say so.
    check("it does NOT claim to have installed when it found no Fusion",
          "Copied add-in to" in out and "Installed add-in to" not in out)
    check("  ...and warns the path is a guess", "GUESS" in out)
    check("  ...listing the folders it searched", "Autodesk Fusion 360/API/AddIns" in out)

section("it reports what it is replacing")
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    dest = home / ADDIN_REL
    dest.mkdir(parents=True)
    (dest / "project_path.txt").write_text("/somewhere/else/ai_cad")
    code, out = run(home, "--dry-run")
    check("an install pointing elsewhere is called out",
          "REPLACING an install that pointed at: /somewhere/else/ai_cad" in out)
    check("  ...and the dry run still changed nothing",
          (dest / "project_path.txt").read_text() == "/somewhere/else/ai_cad")

    (dest / "project_path.txt").write_text(str(ROOT))
    _, out_same = run(home, "--dry-run")
    check("re-running from the same checkout is not called a replacement",
          "REPLACING" not in out_same and "same checkout" in out_same)

section("running from a worktree is called out")
# The mistake this exists to prevent: installing from a worktree points Fusion
# at it, and nothing said so.
with tempfile.TemporaryDirectory() as tmp:
    code, out = run(Path(tmp), "--dry-run")
    in_worktree = ".claude/worktrees/" in str(ROOT)
    if in_worktree:
        check("the worktree warning fires when run from one", "WORKTREE" in out)
        check("  ...explaining Fusion will drive it", "drive this worktree" in out)
    else:
        check("no spurious worktree warning from a normal checkout",
              "WORKTREE" not in out)

section("the next steps a user actually needs are printed")
with tempfile.TemporaryDirectory() as tmp:
    _, out_full = run(Path(tmp))
for needed, why in [
    ("Scripts and Add-Ins", "where to find it in Fusion"),
    ("Run on Startup", "how to enable it"),
    ("Stop it and Run again", "the reload gotcha — Fusion keeps the old copy"),
    ("fusion_selftest.py", "how to confirm it worked"),
]:
    check(f"mentions {needed!r} — {why}", needed in out_full)

section("Fusion's AddIns folder is found on Windows too, not just macOS")
# This is what a Windows Fusion install actually documents:
# %APPDATA%\Autodesk\<app>\API\AddIns. Hardcoded to the macOS path alone,
# this always reported "no Fusion found" on Windows however correctly it
# was installed there.
_real_platform = sys.platform
_real_appdata = os.environ.get("APPDATA")
try:
    sys.platform = "win32"
    os.environ["APPDATA"] = r"C:\Users\alex\AppData\Roaming"
    root = installer_module._autodesk_root()
    check("uses %APPDATA%\\Autodesk on win32, not the macOS path",
          root == Path(r"C:\Users\alex\AppData\Roaming") / "Autodesk", str(root))

    del os.environ["APPDATA"]
    root_fallback = installer_module._autodesk_root()
    check("falls back to ~/AppData/Roaming when APPDATA is unset",
          root_fallback == Path.home() / "AppData" / "Roaming" / "Autodesk",
          str(root_fallback))
finally:
    sys.platform = _real_platform
    if _real_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _real_appdata

_current = installer_module._autodesk_root()
if sys.platform == "win32":
    _expected = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "Autodesk"
else:
    _expected = Path.home() / "Library" / "Application Support" / "Autodesk"
check("the real running platform resolves to its own documented path",
      _current == _expected, f"{_current} vs {_expected}")

raise SystemExit(report(min_checks=20))
