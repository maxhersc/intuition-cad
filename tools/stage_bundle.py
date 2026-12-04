#!/usr/bin/env python3
"""Copy the Python half of Intuition CAD into an app bundle's `Resources/athena/`.

    python3 tools/stage_bundle.py "Intuition CAD.app/Contents/Resources/athena"
    python3 tools/stage_bundle.py DEST --precompile "Intuition CAD.app/Contents/Resources/python/bin/python3"

`gui/make-release.sh` calls this; it is a script of its own so it can be run
and tested anywhere (no Mac, no Swift, no network). It copies only what the
pipeline needs at run time:

  * every top-level `*.py` (the pipeline, the bridge, the catalog, the checks),
    except the two developer tools that drive other programs
    (`baseline_run.py`, `model_bench.py`);
  * `agents/`, `kernel/` (the code that runs inside the CAD kernel),
    `parts/` (the sourced parts library) and `data/` (sourced materials);
  * `requirements.txt`, which the release script installs into the bundled
    Python.

Not copied: `tests/`, `docs/`, `benchmark/`, `tools/`, `gui/`, the markdown
notes, `.env`, run logs, renders. A staged tree must run from a read-only
folder: `paths.py` sends everything the pipeline writes to Intuition CAD's support
folder when it sits at `.../Contents/Resources/athena`.

`bundle.json` records the commit it was cut from, so a bug report can say
which build it was.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Top-level modules a person never needs: they drive other programs.
SKIP_MODULES = {"baseline_run.py", "model_bench.py"}
#: Folders copied whole.
PACKAGES = ("agents", "kernel", "parts", "data")
#: Other files copied as they are.
FILES = ("requirements.txt",)

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def commit(source: Path) -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=source,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def stage(dest: Path, source: Path = ROOT) -> list[str]:
    """Replace `dest` with a fresh copy of the runtime files; the names copied."""
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    copied = []
    for path in sorted(source.glob("*.py")):
        if path.name in SKIP_MODULES:
            continue
        shutil.copy2(path, dest / path.name)
        copied.append(path.name)
    for name in PACKAGES:
        shutil.copytree(source / name, dest / name, ignore=_IGNORE)
        copied.append(name + "/")
    for name in FILES:
        shutil.copy2(source / name, dest / name)
        copied.append(name)
    (dest / "bundle.json").write_text(json.dumps({"commit": commit(source)}) + "\n")
    return copied


def precompile(dest: Path, python: str) -> None:
    """Compile every module with `python`, which must be the interpreter the
    app will run them with: a `.pyc` is tied to its version. `unchecked-hash`
    because the bundle never changes after this: Python never compares the
    file's time and, with `paths._seal_bundle`, never writes one. Run it
    BEFORE signing."""
    subprocess.run([python, "-m", "compileall", "-q", "-f",
                    "--invalidation-mode", "unchecked-hash", str(dest)],
                   check=True)


def main(argv: list[str]) -> int:
    args = argv[1:]
    python = None
    if "--precompile" in args:
        i = args.index("--precompile")
        python = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    if len(args) != 1 or (python is None and "--precompile" in argv):
        print(__doc__)
        return 2
    copied = stage(Path(args[0]))
    if python:
        precompile(Path(args[0]), python)
    print(f"staged {len(copied)} entries into {args[0]}"
          + (" and precompiled them" if python else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
