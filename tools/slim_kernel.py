"""Cut FreeCAD's own release down to what Intuition CAD's kernel loads.

    python3 tools/slim_kernel.py <FreeCAD folder> <output folder> [--archive FILE.tar.xz]

The kernel is `freecadcmd` with no window: OpenCASCADE, a few FreeCAD modules, numpy,
scipy, shapely and Pillow, and gmsh and ccx beside it as programs of their own. FreeCAD's
release also carries Qt's window half, LLVM, ffmpeg, OpenVINO, point-cloud and building
libraries, documentation and icons, which nothing here opens.

NOTHING IS CHANGED, ONLY LEFT OUT: every file kept is byte for byte FreeCAD's. What is kept
is worked out, not listed: the programs, modules and packages below, then every library any
of them names, and theirs, until no more are found. `THIRD_PARTY.txt` names every package a
kept file came from, with its version, licence and where it was built from.

macOS (otool), Linux (readelf), Windows (`pip install pefile`): run on the platform the
folder is for.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

PROGRAMS = ("freecadcmd", "FreeCADCmd", "gmsh", "ccx", "python", "python3.11")
MODULES = ("Part", "Mesh", "MeshPart", "Import", "Material", "Measure", "Sketcher", "Points",
           "PartDesign", "_PartDesign", "Materials")
PACKAGES = ("numpy", "numpy.libs", "scipy", "scipy.libs", "shapely", "shapely.libs", "PIL",
            "pillow", "pillow.libs", "freecad")
DATA = ("share/opencascade", "share/OpenCASCADE", "share/licenses", "fonts", "ssl", "Ext/freecad",
        "data/Mod")
SKIP_DIRS = {"__pycache__", "tests", "test", "idlelib", "tkinter", "lib2to3", "ensurepip",
             "turtledemo", "include"}
SKIP_ENDS = (".pyc", ".a", ".lib", ".pdb", ".pyi", ".h", ".pyx", ".pxd", ".c")
#: Python's own extension modules nothing here uses: readline is GPL-3, the rest are Tk
#: and Python's tests of itself.
SKIP_EXTENSIONS = ("readline", "_tkinter", "_test", "_ctypes_test", "xxlimited")
BINARY = (".so", ".dylib", ".dll", ".pyd", ".exe")


def root_of(folder: Path) -> Path:
    """The folder that holds `bin/`, `lib/` and `Mod/`."""
    for tail in ("Contents/Resources", "usr", "squashfs-root/usr", ""):
        if (folder / tail / "bin").is_dir() and (folder / tail / "Mod").is_dir():
            return folder / tail
    raise SystemExit(f"no FreeCAD in {folder}: no folder with bin/ and Mod/")


def is_binary(path: Path) -> bool:
    return path.suffix.lower() in BINARY or ".so." in path.name


def named(path: Path) -> list[str]:
    """The file names of the libraries *path* asks the loader for."""
    if sys.platform == "win32":
        import pefile
        try:
            pe = pefile.PE(str(path), fast_load=True)
        except pefile.PEFormatError:
            return []
        pe.parse_data_directories(directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        found = [e.dll.decode() for key in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
                 for e in getattr(pe, key, [])]
        # a library that only passes calls on (libcblas.dll to openblas.dll) names the
        # other in what it exports, not in what it imports
        for symbol in getattr(getattr(pe, "DIRECTORY_ENTRY_EXPORT", None), "symbols", []):
            if symbol.forwarder:
                other = symbol.forwarder.decode().rsplit(".", 1)[0]
                found.append(other if other.lower().endswith(".dll") else other + ".dll")
        pe.close()
        found = list(dict.fromkeys(found))
        return found
    if sys.platform == "darwin":
        out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True).stdout
        return [Path(line.split(" (")[0].strip()).name for line in out.splitlines()[1:]
                if not line.strip().startswith(("/usr/lib/", "/System/"))]
    out = subprocess.run(["readelf", "-d", str(path)], capture_output=True, text=True).stdout
    return [line.split("[")[1].split("]")[0] for line in out.splitlines() if "(NEEDED)" in line]


def fonts(root: Path, site: Path) -> list[Path]:
    """The font labels are drawn in (`surface.font_path`): with no fonts folder, as in the
    Windows release, matplotlib's copy of the same one."""
    if any((root / "fonts").glob("DejaVuSans*.ttf")):
        return []
    return [p for p in [site / "matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf"] if p.is_file()]


def python_dirs(root: Path) -> tuple[Path, Path]:
    """(the standard library, site-packages)."""
    for lib in [*sorted((root / "lib").glob("python3.*")), root / "bin" / "Lib"]:
        if (lib / "site-packages").is_dir() and not lib.is_symlink():
            return lib, lib / "site-packages"
    raise SystemExit(f"no Python in {root}")


def files_in(folder: Path, skip: tuple = ()) -> list[Path]:
    out = []
    for where, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d not in skip]
        out += [Path(where) / f for f in files if not f.lower().endswith(SKIP_ENDS)]
    return out


def wanted(root: Path) -> set[Path]:
    """Every file to keep. A link and what it points to are both kept."""
    std, site = python_dirs(root)
    # by listing: on a disk that ignores case, asking for FreeCADCmd finds freecadcmd
    # under a name that is not its own
    keep = [p for p in (root / "bin").iterdir() if p.name.removesuffix(".exe") in PROGRAMS]
    keep += [p for p in files_in(std, ("site-packages",))
             if not p.name.startswith(SKIP_EXTENSIONS)]
    if (root / "bin" / "DLLs").is_dir():
        keep += [p for p in files_in(root / "bin" / "DLLs")
                 if not p.name.startswith(SKIP_EXTENSIONS)]
    for entry in site.iterdir():
        stem = entry.name.split("-")[0].lower()
        if stem in {p.lower() for p in PACKAGES}:
            keep += files_in(entry) if entry.is_dir() else [entry]
    keep += fonts(root, site)
    for name in MODULES:
        for folder in (root / "Mod" / name, root / "share" / "Mod" / name,
                       root / "data" / "Mod" / name):
            keep += [p for p in files_in(folder) if not p.stem.endswith("Gui")]
        for ending in (".so", ".pyd", ".dylib"):
            for where in (root / "lib", root / "bin"):
                keep += [p for p in (where / f"{name}{ending}",) if p.exists()]
    for name in DATA:
        if name != "data/Mod":
            keep += files_in(root / name)
    # the libraries they name, and theirs
    places: dict[str, Path] = {}
    for where in (root / "lib", root / "bin"):
        for p in where.iterdir() if where.is_dir() else ():
            if p.is_file() and is_binary(p):
                places.setdefault(p.name.lower(), p)
    done: set[Path] = set()
    todo = list(keep)
    while todo:
        p = todo.pop()
        if p in done:
            continue
        done.add(p)
        if p.is_symlink():
            to = p.parent / os.readlink(p)
            if to.exists():
                todo.append(Path(os.path.normpath(to)))
            continue
        if not (is_binary(p) or p.parent == root / "bin"):
            continue
        for name in named(p):
            beside = p.parent / name
            found = beside if beside.is_file() else places.get(name.lower())
            if found is not None:
                todo.append(found)
    return done


def third_party(root: Path, kept: set[Path]) -> str:
    """Which packages the kept files come from (conda's own records, in the release)."""
    rel = {p.relative_to(root).as_posix().lower() for p in kept}
    rows = []
    for record in sorted((root / "conda-meta").glob("*.json")):
        meta = json.loads(record.read_text(encoding="utf-8"))
        if rel & {f.lower().removeprefix("library/") for f in meta.get("files", [])} \
                or rel & {f.lower() for f in meta.get("files", [])}:
            rows.append(f"{meta['name']} {meta['version']}\n    licence: "
                        f"{meta.get('license') or 'not stated'}\n    built by: {meta.get('url')}")
    return ("This folder is part of FreeCAD's own release, with files left out and none changed\n"
            "(tools/slim_kernel.py in github.com/maxhersc/intuition-cad). FreeCAD is LGPL-2.1-or-\n"
            "later; gmsh and CalculiX (ccx) are GPL-2.0-or-later and are run as separate\n"
            "programs. The licence texts are in LICENSES/, and the source of FreeCAD,\n"
            "OpenCASCADE, gmsh and CalculiX is published beside this archive. The packages the\n"
            "files here come from, each with its licence and the conda-forge build that made it:\n\n"
            + "\n".join(rows) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--archive", type=Path)
    ap.add_argument("--licences", type=Path, help="a folder of licence texts to include")
    args = ap.parse_args()
    source = args.source.resolve()
    if sys.platform == "darwin" and source.suffix != ".app":
        source = next(source.glob("FreeCAD*.app"))
    root = root_of(source)
    keep = wanted(root)
    top = args.out / source.name if source.suffix == ".app" else args.out
    into = top / root.relative_to(source)
    shutil.rmtree(top, ignore_errors=True)
    for p in sorted(keep):
        to = into / p.relative_to(root)
        to.parent.mkdir(parents=True, exist_ok=True)
        if p.is_symlink():
            to.symlink_to(os.readlink(p))
        else:
            shutil.copy2(p, to)
    # a library is often asked for by a link's name: keep each link to a kept file
    real = {Path(os.path.realpath(p)) for p in keep}
    for where in (root / "lib", root / "bin"):
        for p in where.iterdir() if where.is_dir() else ():
            to = into / p.relative_to(root)
            if p.is_symlink() and not os.path.lexists(to) and Path(os.path.realpath(p)) in real:
                to.symlink_to(os.readlink(p))
    (into / "THIRD_PARTY.txt").write_text(third_party(root, keep), encoding="utf-8")
    if args.licences:
        shutil.copytree(args.licences, into / "LICENSES", dirs_exist_ok=True)
    size = sum(p.stat().st_size for p in top.rglob("*") if p.is_file() and not p.is_symlink())
    print(f"{len(keep)} files, {size / 1e6:.0f} MB in {top}")
    if args.archive:
        with tarfile.open(args.archive, "w:xz", preset=9) as tar:
            for p in sorted(args.out.iterdir()):
                tar.add(p, p.name)
        print(f"{args.archive}: {args.archive.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
