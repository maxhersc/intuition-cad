"""paths.py — where Intuition CAD's files are, whether run from a checkout or from the app.

Three ways to run the same Python:

  * A CHECKOUT (a developer, the terminal, the test suite). The source folder
    is writable and is where renders, the mesh and the run logs have always
    gone. Nothing here changes that.
  * AN INSTALLED WHEEL (`uvx intuition-cad`, PACKAGING.md), marked by an
    `INSTALLED` file beside this one. It lives in `uv`'s cache, so its
    files go to the support folder's `run/`, as the app's did.
  * THE APP (`Intuition CAD.app/Contents/Resources/athena/`, built by
    `gui/make-release.sh`). The bundle is signed and may sit in a folder the
    person cannot write to, so nothing may be written beside the source. Those
    files go to `~/Library/Application Support/Athena/run/` instead.

The bundle's layout, which `tools/stage_bundle.py` produces and this module
reads:

    Intuition CAD.app/Contents/Resources/
        athena/    this code (gui_bridge.py, llm.py, kernel/, parts/, ...)
        python/    a relocatable Python with the requirements installed
        kernel/    FreeCAD.app, Intuition CAD's CAD kernel (optional; see below)

`AI_CAD_RUNTIME_DIR` moves the writable folder in either mode. No model, no
CAD, no network: pure functions over the environment and the file's location.

2026-12-09: the release build that made THE APP (`gui/make-release.sh`,
`tools/stage_bundle.py`) went with the Mac app on 2026-12-08 (MCP_ONLY.md), so
only the checkout branch is reached; the bundle branch is kept and dead.
"""

import os
import sys
from pathlib import Path

import portable

ROOT = Path(__file__).resolve().parent


def support_dir() -> Path:
    """Intuition CAD's per-user folder (providers, keys, designs, kernel settings):
    `~/Library/Application Support/Athena` on macOS, `%LOCALAPPDATA%\\Athena` on
    Windows, `~/.local/share/Athena` elsewhere (`portable.support_dir`)."""
    return portable.support_dir()


def bundle_resources(root: Path | None = None) -> Path | None:
    """`.../Intuition CAD.app/Contents/Resources` when this code runs from the app,
    else None. Decided by where the code sits, so a checkout that happens to
    be inside some other `.app` is not mistaken for it: the folder must be
    named `athena`, inside `Resources`, inside `Contents`."""
    here = (root or ROOT).resolve()
    if (here.name == "athena" and here.parent.name == "Resources"
            and here.parent.parent.name == "Contents"):
        return here.parent
    return None


def is_bundled(root: Path | None = None) -> bool:
    return bundle_resources(root) is not None


def is_installed(root: Path | None = None) -> bool:
    """True when this code runs from an installed wheel (`uvx intuition-cad`,
    PACKAGING.md): the wheel's build writes `INSTALLED` beside this file. Such
    a tree sits inside `uv`'s cache, which `uv cache clean` deletes, so nothing
    may be written beside it."""
    return ((root or ROOT).resolve() / "INSTALLED").is_file()


def runtime_dir(root: Path | None = None) -> Path:
    """The folder the pipeline writes its own files to (renders, the mesh, the
    reference photo, run logs). Created on first use, never when merely asked
    about a checkout."""
    named = (os.environ.get("AI_CAD_RUNTIME_DIR") or "").strip()
    if named:
        path = Path(named).expanduser()
    elif is_bundled(root) or is_installed(root):
        path = support_dir() / "run"
    else:
        return (root or ROOT).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _seal_bundle(root: Path | None = None) -> None:
    """Python must not write `__pycache__` into a signed bundle: it would add
    files to a sealed app and break its signature. The release script
    precompiles the bytecode before signing (`make-release.sh`), so imports
    lose nothing. Runs on import, so `paths` has to be among the first things
    the bridge imports."""
    if is_bundled(root):
        sys.dont_write_bytecode = True


def bundled_kernel_dir(root: Path | None = None) -> Path | None:
    """`Resources/kernel`, where the app carries its FreeCAD, when it exists."""
    res = bundle_resources(root)
    if res is None:
        return None
    path = res / "kernel"
    return path if path.is_dir() else None


_seal_bundle()
