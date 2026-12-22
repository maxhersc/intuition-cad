"""Fetch Intuition CAD's CAD kernel: FreeCAD 1.1, cut down to the files it uses
(`SLIM`, from Intuition CAD's own GitHub release), else FreeCAD's own whole release
(PACKAGING.md section 5).

`intuition-cad install` (and `intuition-cad kernel`) call `fetch()` when
`kernel_client.find_kernel()` finds nothing. One release is PINNED
(`RELEASE`), each platform's file with its size and SHA-256 as GitHub
publishes them; a download that does not match is deleted and nothing is
installed. The small files are FreeCAD's (LGPL), gmsh's and CalculiX's (GPL) unchanged:
their licences are inside and their source is beside them on the same release page
(`tools/slim_kernel.py`, `tools/kernel_sources.py`).

FreeCAD's own, when the small one is not used:

    macOS   the .dmg for this architecture, mounted read-only with `hdiutil`,
            FreeCAD.app copied out with `ditto` into
            <support>/kernel/FreeCAD-<release>/  (where find_kernel looks)
    Linux   the AppImage, unpacked with `--appimage-extract` (no FUSE needed)
            into ~/.local/share/Athena/kernel/FreeCAD-<release>/squashfs-root/
    Windows the PORTABLE .7z (not the installer: nothing is installed system-
            wide and no administrator is asked), unpacked with the `tar.exe`
            Windows 10 and 11 carry in System32 (libarchive, which reads 7z),
            else a `7z` on PATH, into
            %LOCALAPPDATA%\\Athena\\kernel\\FreeCAD-<release>\\bin\\freecadcmd.exe
            (the archive's one top folder is dropped: docs/WINDOWS.md)

Prints progress through the `say` callback only (the MCP server's stdout is
the protocol; this runs from the command line). No model, no project.
"""
from __future__ import annotations

import hashlib
import lzma
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import kernel_client
import portable

RELEASE = "1.1.4"
BASE_URL = f"https://github.com/FreeCAD/FreeCAD/releases/download/{RELEASE}/"


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha256: str


#: (sys.platform, machine) -> the release file. Sizes and digests are GitHub's
#: for FreeCAD's 1.1.4 release (read 2026-12-09 with `gh api
#: repos/FreeCAD/FreeCAD/releases/tags/1.1.4`).
ASSETS = {
    ("darwin", "arm64"): Asset(
        "FreeCAD_1.1.4-macOS-arm64-py311.dmg", 649760538,
        "071343b4abb70492b75c973f41eaf1d2528f9b9c7ea018d22a4f46ae14d27ac0"),
    ("darwin", "x86_64"): Asset(
        "FreeCAD_1.1.4-macOS-x86_64-py311.dmg", 720059196,
        "e173d0dcf47a5166b59cbb33adccf54cd751eb9ceaa2c86486230d0d079648c1"),
    ("linux", "x86_64"): Asset(
        "FreeCAD_1.1.4-Linux-x86_64-py311.AppImage", 820812280,
        "f6dc6ba676e5ac96a565ebc8d657232f94c6158e85b4352141bd1a46f6b43434"),
    ("linux", "aarch64"): Asset(
        "FreeCAD_1.1.4-Linux-aarch64-py311.AppImage", 755591688,
        "675d1a4295b2183e0e1d816a4b5557dcb63aeced4e60aaa28d6c3686f4c71dc9"),
    # Windows x86_64, the portable archive (docs/WINDOWS.md). NOT read from the
    # GitHub API like the four above: this session could not reach it (403).
    # The size is the `Content-Length` GitHub's release download served and the
    # SHA-256 was computed here over the whole file downloaded from BASE_URL
    # (2026-12-13); its listing (38,796 entries, one top folder
    # `FreeCAD_1.1.4-Windows-x86_64-py311/`, with `bin/freecadcmd.exe`,
    # `bin/gmsh.exe` and `bin/ccx.exe`) was read from that file, and libarchive
    # 3.7.2 unpacked all of it (LZMA2 + BCJ2). To confirm against GitHub's own
    # digest: `gh api repos/FreeCAD/FreeCAD/releases/tags/1.1.4 --jq '.assets[] |
    # select(.name | test("Windows-x86_64-py311.7z$")) | [.size, .digest]'`.
    ("win32", "x86_64"): Asset(
        "FreeCAD_1.1.4-Windows-x86_64-py311.7z", 418088341,
        "4828741fc91ee37fafcdb97a1abacb18b04ba451ac4372d9ff7a7349b36f4d6d"),
}

#: The SLIM kernel: FreeCAD's own files for that platform with what Intuition CAD never
#: opens left out (`tools/slim_kernel.py`, built and tested by `.github/workflows/
#: kernel.yml`), a tenth of the download. Tried first; anything wrong with it falls back
#: to FreeCAD's own file above. A platform with none listed uses FreeCAD's.
SLIM_URL = f"https://github.com/maxhersc/intuition-cad/releases/download/kernel-{RELEASE}/"
SLIM: dict[tuple[str, str], Asset] = {
    ("darwin", "arm64"): Asset(
        "intuition-cad-kernel-1.1.4-macos-arm64.tar.xz", 80524844,
        "f9dedf60e8a921e23237d42736a0fdcb031f896d2e67942c6e41ce47bf5a593d"),
    ("darwin", "x86_64"): Asset(
        "intuition-cad-kernel-1.1.4-macos-x86_64.tar.xz", 96838416,
        "848de92685f1928b9b27d33891910b528eac2342010f953e31de87ce4caaa9b1"),
    ("linux", "x86_64"): Asset(
        "intuition-cad-kernel-1.1.4-linux-x86_64.tar.xz", 126442256,
        "bda9122312b2d385e957d3d3b2dadcfddcbc7f2afcbd81e431249cf96339cbd3"),
    ("linux", "aarch64"): Asset(
        "intuition-cad-kernel-1.1.4-linux-aarch64.tar.xz", 103786572,
        "906c3370df7862435277d6ab45988119902ffaf79179baf208c7379ef8c732ae"),
    ("win32", "x86_64"): Asset(
        "intuition-cad-kernel-1.1.4-windows-x86_64.tar.xz", 82544888,
        "343735765dd6dc1560e4b7e8028b4b0d9a975a5e0c429ac5b93c6607556d1e07"),
}
#: An .tar.xz of the slim kernel unpacks to about five times its size.
SLIM_SPACE_FACTOR = 7.0

#: Free space asked for, as a multiple of the download: on macOS arm64 the
#: 650 MB disk image unpacked to 2.6 GB (measured 2026-12-09), and the image
#: stays until it is unpacked.
SPACE_FACTOR = 5.0
#: Per platform where it differs: Windows' 418 MB archive unpacks to 2.3 GB
#: (measured 2026-12-13), and the archive stays until it is unpacked.
SPACE_FACTORS = {"win32": 7.0}
CHUNK = 1 << 20
#: How the Windows archive is unpacked, when a test or a person says so:
#: ("tar" | "7z", path to the program). None: `seven_zip_tool()` looks.
SEVEN_ZIP_TOOL: tuple[str, str] | None = None


class FetchError(RuntimeError):
    """The kernel could not be fetched; the message says why and what to do."""


def machine() -> tuple[str, str]:
    plat = portable.system()
    arch = platform.machine().lower()
    arch = {"amd64": "x86_64", "arm64": "arm64" if plat == "darwin" else "aarch64",
            "aarch64": "aarch64" if plat == "linux" else "arm64"}.get(arch, arch)
    return plat, arch


def asset_for(key: tuple[str, str] | None = None) -> Asset:
    key = key or machine()
    if key not in ASSETS:
        raise FetchError(
            f"FreeCAD {RELEASE} has no build Intuition CAD can use on {key[0]} {key[1]}. "
            f"It runs on macOS (arm64, x86_64), Linux (x86_64, aarch64) and Windows "
            f"(x86_64). "
            f"Set AI_CAD_KERNEL to a FreeCAD 1.1 `freecadcmd` if you have one.")
    return ASSETS[key]


def kernel_home() -> Path:
    """The folder kernels are unpacked into, where `find_kernel` looks."""
    return kernel_client.kernel_dir()


def space_factor(key: tuple[str, str] | None = None) -> float:
    plat = (key or machine())[0]
    return max(SPACE_FACTOR, SPACE_FACTORS.get(plat, SPACE_FACTOR))


def target_dir() -> Path:
    return kernel_home() / f"FreeCAD-{RELEASE}"


def _human(n: int) -> str:
    return f"{n / 1e6:.0f} MB"


def download(url: str, dest: Path, asset: Asset, say=print, opener=None) -> None:
    """Stream `url` to `dest`, checking the size and SHA-256 as it goes. A file
    that does not match is deleted and FetchError raised."""
    if opener is None:
        ctx = None
        try:
            import web_facts
            ctx = web_facts.tls_context()
        except Exception:   # noqa: BLE001 — the system's own store then
            ctx = None
        opener = lambda u: urllib.request.urlopen(u, timeout=60, context=ctx)  # noqa: E731
    digest = hashlib.sha256()
    got = 0
    shown = -1
    try:
        with opener(url) as response, open(dest, "wb") as out:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                got += len(block)
                tenth = got * 10 // max(asset.size, 1)
                if tenth != shown and tenth <= 10:
                    shown = tenth
                    say(f"  {_human(got)} of {_human(asset.size)}")
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise FetchError(f"the download of {url} failed: {exc}. Nothing was installed; "
                         f"run it again.") from None
    if got != asset.size or digest.hexdigest() != asset.sha256:
        dest.unlink(missing_ok=True)
        raise FetchError(
            f"the download of {asset.name} does not match FreeCAD's published file "
            f"({got} bytes, SHA-256 {digest.hexdigest()[:16]}...; expected {asset.size} "
            f"bytes, {asset.sha256[:16]}...). It was deleted and nothing was installed.")


def _unpack_dmg(dmg: Path, into: Path) -> None:
    mount = Path(tempfile.mkdtemp(prefix="intuition-cad-dmg-"))
    attach = subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen",
                             "-mountpoint", str(mount), str(dmg)],
                            capture_output=True, text=True)
    if attach.returncode != 0:
        raise FetchError(f"the disk image could not be opened: {attach.stderr.strip()}")
    try:
        apps = sorted(mount.glob("FreeCAD*.app"))
        if not apps:
            raise FetchError(f"the disk image holds no FreeCAD*.app ({sorted(p.name for p in mount.iterdir())})")
        into.mkdir(parents=True, exist_ok=True)
        dest = into / apps[0].name
        copy = subprocess.run(["ditto", str(apps[0]), str(dest)], capture_output=True, text=True)
        if copy.returncode != 0:
            raise FetchError(f"FreeCAD could not be copied out of the disk image: "
                             f"{copy.stderr.strip()}")
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], capture_output=True)
        shutil.rmtree(mount, ignore_errors=True)


def _unpack_appimage(image: Path, into: Path) -> None:
    into.mkdir(parents=True, exist_ok=True)
    image.chmod(0o755)
    done = subprocess.run([str(image), "--appimage-extract"], cwd=str(into),
                          capture_output=True, text=True)
    if done.returncode != 0 or not (into / "squashfs-root").is_dir():
        raise FetchError(f"the AppImage could not be unpacked: "
                         f"{(done.stderr or done.stdout).strip()[-300:]}")


def seven_zip_tool() -> tuple[str, str] | None:
    """What unpacks the Windows archive: `SEVEN_ZIP_TOOL` when set; else
    Windows' own `%SYSTEMROOT%\\System32\\tar.exe` (bsdtar, which reads 7z;
    a `tar` found on PATH first may be Git's GNU tar, which does not, so the
    system one is named by its path); else `7z` / `7za` on PATH; else `bsdtar`.
    None when there is none."""
    if SEVEN_ZIP_TOOL:
        return SEVEN_ZIP_TOOL
    root = os.environ.get("SYSTEMROOT", "").strip()
    if root:
        tar = Path(root) / "System32" / "tar.exe"
        if tar.is_file():
            return ("tar", str(tar))
    for name in ("7z", "7za"):
        found = shutil.which(name)
        if found:
            return ("7z", found)
    found = shutil.which("bsdtar")
    return ("tar", found) if found else None


def _unpack_7z(archive: Path, into: Path) -> None:
    """Unpack FreeCAD's Windows archive so that `into/bin/freecadcmd.exe` is the
    program: the archive's single top folder is dropped (kept short: Windows'
    260-character path limit, and the archive's longest entry is 183)."""
    tool = seven_zip_tool()
    if tool is None:
        raise FetchError(
            "nothing here can unpack a .7z archive: Windows 10 (1803) and 11 carry "
            "tar.exe in System32, which does; on an older system install 7-Zip "
            "(7z on PATH) and run this again, or unpack the archive by hand and "
            "set AI_CAD_KERNEL to its bin\\freecadcmd.exe.")
    kind, program = tool
    scratch = into.parent / ".x"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    argv = ([program, "-xf", str(archive), "-C", str(scratch)] if kind == "tar"
            else [program, "x", "-y", f"-o{scratch}", str(archive)])
    try:
        done = subprocess.run(argv, capture_output=True, text=True, **portable.popen_flags())
        if done.returncode != 0:
            raise FetchError(f"the archive could not be unpacked by {program}: "
                             f"{(done.stderr or done.stdout).strip()[-300:]}")
        top = [p for p in scratch.iterdir()]
        if len(top) == 1 and top[0].is_dir():
            top[0].rename(into)
        else:
            scratch.rename(into)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _unpack_tar(archive: Path, into: Path) -> None:
    into.mkdir(parents=True)
    try:
        with tarfile.open(archive, "r:xz") as tar:
            tar.extractall(into, filter="tar")
    except (tarfile.TarError, lzma.LZMAError, EOFError, OSError) as exc:
        raise FetchError(f"{archive.name} could not be unpacked: {exc}") from None


def command_in(folder: Path) -> Path | None:
    """The `freecadcmd` inside a folder this module unpacked, or None."""
    if not folder.is_dir():
        return None
    for app in sorted(folder.glob("FreeCAD*.app"), reverse=True):
        for rel in kernel_client._RELATIVE:
            if (app / rel).exists():
                return app / rel
    return kernel_client._in_folder(folder)


def fetch(say=print, base_url: str | None = None, key: tuple[str, str] | None = None,
          opener=None, replace: bool = False, full: bool = False) -> Path:
    """Download, check and unpack the pinned FreeCAD; return its `freecadcmd`. The slim
    kernel is used where there is one (`SLIM`), FreeCAD's own whole release when there is
    not, when the slim one fails, or when *full*.

    A working kernel already in `target_dir()` is kept and returned, unless
    `replace`; then the new one is downloaded and unpacked FIRST and the old
    one removed only after, so a failed download never leaves the person with
    no kernel. Raises FetchError, having changed nothing, on any failure."""
    key = key or machine()
    asset = asset_for(key)
    have = command_in(target_dir())
    if have and not replace:
        say(f"FreeCAD {RELEASE} is already installed: {have}")
        return have
    slim = SLIM.get(key)
    if slim is not None and not full:
        try:
            return _install(slim, base_url or SLIM_URL, key, say, opener, slim=True)
        except FetchError as exc:
            say(f"The small kernel could not be used ({exc}) Getting FreeCAD's own instead.")
    return _install(asset, base_url or BASE_URL, key, say, opener)


def _starts(program: Path) -> None:
    """The slim kernel has to run HERE before it replaces anything."""
    try:
        done = subprocess.run([str(program), "-c", "import Part, Mesh; print('READY')"],
                              capture_output=True, text=True, timeout=180, errors="replace",
                              stdin=subprocess.DEVNULL)
        if "READY" in done.stdout:
            return
        why = (done.stderr or done.stdout).strip().splitlines()[-1:] or [f"exit {done.returncode}"]
    except (OSError, subprocess.TimeoutExpired) as exc:
        why = [str(exc)]
    raise FetchError(f"it does not start on this machine: {why[0]}.")


def _install(asset: Asset, base: str, key, say, opener, slim: bool = False) -> Path:
    home, target = kernel_home(), target_dir()
    home.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(home).free
    factor = SLIM_SPACE_FACTOR if slim else space_factor(key)
    if free < asset.size * factor:
        raise FetchError(f"{_human(free)} free in {home}; the kernel needs about "
                         f"{_human(int(asset.size * factor))} while it is unpacked.")
    url = base + asset.name
    say(f"Downloading FreeCAD {RELEASE} ({_human(asset.size)}) from {url}")
    part = home / (asset.name + ".part")
    download(url, part, asset, say=say, opener=opener)
    say("Checked against its published SHA-256. Unpacking..." if slim else
        "Checked against FreeCAD's published SHA-256. Unpacking...")
    staging = home / f".unpacking-{RELEASE}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        if slim:
            _unpack_tar(part, staging)
        elif key[0] == "darwin":
            _unpack_dmg(part, staging)
        elif key[0] == "win32":
            _unpack_7z(part, staging)
        else:
            _unpack_appimage(part, staging)
        if command_in(staging) is None:
            raise FetchError(f"FreeCAD was unpacked but no `freecadcmd` is in it "
                             f"({sorted(p.name for p in staging.iterdir())}).")
        if slim:
            _starts(command_in(staging))
        old = None
        if target.exists():
            old = home / f".replaced-{RELEASE}"
            shutil.rmtree(old, ignore_errors=True)
            target.rename(old)
        staging.rename(target)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        part.unlink(missing_ok=True)
    found = command_in(target)
    say(f"The kernel is at {found}")
    return found


def remove(say=print) -> bool:
    """Delete every kernel this module unpacked (`FreeCAD-*` in `kernel_home`).
    Returns whether anything was removed."""
    home = kernel_home()
    gone = False
    for path in sorted(home.glob("FreeCAD-*")) if home.is_dir() else []:
        shutil.rmtree(path, ignore_errors=True)
        say(f"Removed {path}")
        gone = True
    return gone


if __name__ == "__main__":
    try:
        fetch()
    except FetchError as exc:
        print(exc)
        raise SystemExit(1)
