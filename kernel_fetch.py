"""Fetch Intuition CAD's CAD kernel: FreeCAD 1.1, from FreeCAD's own release
(PACKAGING.md section 5).

`intuition-cad install` (and `intuition-cad kernel`) call `fetch()` when
`kernel_client.find_kernel()` finds nothing. One release is PINNED
(`RELEASE`), each platform's file with its size and SHA-256 as GitHub
publishes them; a download that does not match is deleted and nothing is
installed. Intuition CAD redistributes none of FreeCAD (LGPL) or the gmsh and
CalculiX inside it (GPL): the person's machine downloads them from FreeCAD.

    macOS   the .dmg for this architecture, mounted read-only with `hdiutil`,
            FreeCAD.app copied out with `ditto` into
            <support>/kernel/FreeCAD-<release>/  (where find_kernel looks)
    Linux   the AppImage, unpacked with `--appimage-extract` (no FUSE needed)
            into ~/.local/share/Athena/kernel/FreeCAD-<release>/squashfs-root/

Prints progress through the `say` callback only (the MCP server's stdout is
the protocol; this runs from the command line). No model, no project.
"""
from __future__ import annotations

import hashlib
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import kernel_client
import paths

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
}

#: Free space asked for, as a multiple of the download: on macOS arm64 the
#: 650 MB disk image unpacked to 2.6 GB (measured 2026-12-09), and the image
#: stays until it is unpacked.
SPACE_FACTOR = 5.0
CHUNK = 1 << 20


class FetchError(RuntimeError):
    """The kernel could not be fetched; the message says why and what to do."""


def machine() -> tuple[str, str]:
    plat = "darwin" if sys.platform == "darwin" else (
        "linux" if sys.platform.startswith("linux") else sys.platform)
    arch = platform.machine().lower()
    arch = {"amd64": "x86_64", "arm64": "arm64" if plat == "darwin" else "aarch64",
            "aarch64": "aarch64" if plat == "linux" else "arm64"}.get(arch, arch)
    return plat, arch


def asset_for(key: tuple[str, str] | None = None) -> Asset:
    key = key or machine()
    if key not in ASSETS:
        raise FetchError(
            f"FreeCAD {RELEASE} has no build Intuition CAD can use on {key[0]} {key[1]}. "
            f"It runs on macOS (arm64, x86_64) and Linux (x86_64, aarch64). "
            f"Set AI_CAD_KERNEL to a FreeCAD 1.1 `freecadcmd` if you have one.")
    return ASSETS[key]


def kernel_home() -> Path:
    """The folder kernels are unpacked into, where `find_kernel` looks."""
    if sys.platform == "darwin":
        return paths.support_dir() / "kernel"
    return kernel_client.linux_kernel_dir()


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
            import research
            ctx = research.tls_context()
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
          opener=None, replace: bool = False) -> Path:
    """Download, check and unpack the pinned FreeCAD; return its `freecadcmd`.

    A working kernel already in `target_dir()` is kept and returned, unless
    `replace`; then the new one is downloaded and unpacked FIRST and the old
    one removed only after, so a failed download never leaves the person with
    no kernel. Raises FetchError, having changed nothing, on any failure."""
    key = key or machine()
    asset = asset_for(key)
    home = kernel_home()
    target = target_dir()
    have = command_in(target)
    if have and not replace:
        say(f"FreeCAD {RELEASE} is already installed: {have}")
        return have
    home.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(home).free
    if free < asset.size * SPACE_FACTOR:
        raise FetchError(f"{_human(free)} free in {home}; the kernel needs about "
                         f"{_human(int(asset.size * SPACE_FACTOR))} while it is unpacked.")
    url = (base_url or BASE_URL) + asset.name
    say(f"Downloading FreeCAD {RELEASE} ({_human(asset.size)}) from {url}")
    part = home / (asset.name + ".part")
    download(url, part, asset, say=say, opener=opener)
    say("Checked against FreeCAD's published SHA-256. Unpacking...")
    staging = home / f".unpacking-{RELEASE}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        if key[0] == "darwin":
            _unpack_dmg(part, staging)
        else:
            _unpack_appimage(part, staging)
        if command_in(staging) is None:
            raise FetchError(f"FreeCAD was unpacked but no `freecadcmd` is in it "
                             f"({sorted(p.name for p in staging.iterdir())}).")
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
