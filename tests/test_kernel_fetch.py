"""`kernel_fetch`: the CAD kernel downloaded from FreeCAD's own release
(PACKAGING.md section 5 and step 3).

No network and no real FreeCAD: each case serves a small FAKE release from a
local folder (`file://`), with the asset table pointed at it, under a
throwaway HOME, so the person's own kernel is never touched. The Linux route
runs everywhere (a fake AppImage is a shell script that answers
`--appimage-extract`); the macOS route builds a real small disk image with
`hdiutil` and SKIPS off macOS.

What it pins: the pinned table is whole and well-formed; a download is checked
by size and SHA-256 and one that does not match is deleted with nothing
installed; an installed kernel is kept (and nothing downloaded) unless
`replace`, and a replace that fails leaves the old kernel in place; too little
disk, an unknown platform and an image with no FreeCAD in it each say so;
`remove` deletes only what this module unpacked.

Windows (docs/WINDOWS.md), with `sys.platform` faked: the portable archive is
pinned; it is unpacked by Windows' own System32 `tar.exe`, else `7z`, else
`bsdtar` (each a fake program here that lays out the archive's real top folder
and `bin/freecadcmd.exe`), its one top folder dropped so the kernel is
`FreeCAD-<release>/bin/freecadcmd.exe` under %LOCALAPPDATA%\\Athena\\kernel; with no
unpacker it says what to install; and when this host has libarchive's `bsdtar`,
a REAL small .7z made by it is fetched and unpacked the same way.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if os.name == "nt":
    print("SKIP  the stand-in kernels here are shell scripts; the Windows workflow downloads "
          "and unpacks the real one before the suite")
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="intuition-cad-fetch-"))
HOME = TMP / "home"
HOME.mkdir()
os.environ["HOME"] = str(HOME)          # before paths / kernel_client are imported
os.environ.pop("AI_CAD_KERNEL", None)

from _harness import check, report, section  # noqa: E402

import kernel_fetch as kf  # noqa: E402

REAL_ASSETS = dict(kf.ASSETS)
section("the small kernels published")
check("every platform with a FreeCAD release has a small one", set(kf.SLIM) == set(kf.ASSETS),
      set(kf.ASSETS) - set(kf.SLIM))
check("  ...each pinned by name, size and SHA-256, and far smaller", all(
    a.name.startswith(f"intuition-cad-kernel-{kf.RELEASE}-") and a.name.endswith(".tar.xz")
    and re.fullmatch(r"[0-9a-f]{64}", a.sha256) and 5e7 < a.size < kf.ASSETS[key].size / 3
    for key, a in kf.SLIM.items()), kf.SLIM)
kf.SLIM.clear()         # the rest is FreeCAD's own release until "the slim kernel first"
SERVE = TMP / "release"
SERVE.mkdir()
BASE = SERVE.as_uri() + "/"
quiet = lambda *_: None  # noqa: E731


def fake_appimage(name: str, marker: str = "one") -> kf.Asset:
    """A shell script that unpacks to squashfs-root/usr/bin/freecadcmd."""
    body = ("#!/bin/sh\n"
            "if [ \"$1\" = --appimage-extract ]; then\n"
            "  mkdir -p squashfs-root/usr/bin\n"
            f"  printf '#!/bin/sh\\necho {marker}\\n' > squashfs-root/usr/bin/freecadcmd\n"
            "  chmod 755 squashfs-root/usr/bin/freecadcmd\n"
            "fi\n").encode()
    (SERVE / name).write_bytes(body)
    return kf.Asset(name, len(body), hashlib.sha256(body).hexdigest())


def use(key, asset):
    kf.ASSETS.clear()
    kf.ASSETS.update(REAL_ASSETS)
    kf.ASSETS[key] = asset


LINUX = ("linux", "x86_64")


def raised(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except kf.FetchError as exc:
        return str(exc)
    return None


section("the pinned release")
check("five platforms are pinned: macOS arm64 and x86_64, Linux x86_64 and aarch64, "
      "Windows x86_64",
      set(REAL_ASSETS) == {("darwin", "arm64"), ("darwin", "x86_64"),
                           ("linux", "x86_64"), ("linux", "aarch64"),
                           ("win32", "x86_64")}, sorted(REAL_ASSETS))
win = REAL_ASSETS[("win32", "x86_64")]
check("Windows is the portable .7z, not the installer",
      win.name == f"FreeCAD_{kf.RELEASE}-Windows-x86_64-py311.7z", win)
for key, a in REAL_ASSETS.items():
    check(f"{key[0]} {key[1]}: a file of release {kf.RELEASE}, a size and a SHA-256",
          a.name.startswith(f"FreeCAD_{kf.RELEASE}-") and a.size > 100_000_000
          and re.fullmatch(r"[0-9a-f]{64}", a.sha256),
          a)
check("the URL is FreeCAD's own release page",
      kf.BASE_URL == f"https://github.com/FreeCAD/FreeCAD/releases/download/{kf.RELEASE}/")
check("the kernel goes where find_kernel looks, under the throwaway HOME",
      str(kf.target_dir()).startswith(str(HOME)) and kf.target_dir().name == f"FreeCAD-{kf.RELEASE}",
      kf.target_dir())
msg = raised(kf.asset_for, ("win32", "aarch64"))
check("an unknown platform is said, naming the ones it runs on and AI_CAD_KERNEL",
      msg and "macOS" in msg and "Linux" in msg and "Windows" in msg
      and "AI_CAD_KERNEL" in msg, msg)

section("a fetch (Linux route, a fake AppImage)")
use(LINUX, fake_appimage("fake-one.AppImage", "one"))
said = []
got = kf.fetch(say=said.append, base_url=BASE, key=LINUX)
check("it returns the freecadcmd it unpacked, inside target_dir",
      got is not None and kf.target_dir() in got.parents and got.name == "freecadcmd", got)
check("  ...which runs", subprocess.run([str(got)], capture_output=True, text=True).stdout.strip() == "one")
check("  ...it says the size, the source and that the SHA-256 was checked",
      any("Downloading FreeCAD" in s and BASE in s for s in said)
      and any("SHA-256" in s for s in said), said)
check("  ...and leaves no download or staging folder behind",
      not list(kf.kernel_home().glob("*.part")) and not list(kf.kernel_home().glob(".unpacking-*")),
      sorted(p.name for p in kf.kernel_home().iterdir()))


def no_network(url):
    raise AssertionError(f"downloaded {url} with a kernel already installed")


said = []
again = kf.fetch(say=said.append, base_url=BASE, key=LINUX, opener=no_network)
check("with a kernel installed, a fetch downloads nothing and returns it",
      again == got and any("already installed" in s for s in said), said)

section("a download that does not match")
good = fake_appimage("fake-two.AppImage", "two")
use(LINUX, kf.Asset(good.name, good.size, "0" * 64))
msg = raised(kf.fetch, say=quiet, base_url=BASE, key=LINUX, replace=True)
check("a wrong SHA-256 is refused, saying it does not match FreeCAD's published file",
      msg and "does not match" in msg and "nothing was installed" in msg, msg)
check("  ...the download is deleted", not list(kf.kernel_home().glob("*.part")))
check("  ...and the kernel that was there is untouched",
      subprocess.run([str(got)], capture_output=True, text=True).stdout.strip() == "one")
use(LINUX, kf.Asset(good.name, good.size + 1, good.sha256))
msg = raised(kf.fetch, say=quiet, base_url=BASE, key=LINUX, replace=True)
check("a wrong size is refused the same way", msg and "does not match" in msg, msg)
use(LINUX, kf.Asset("not-there.AppImage", 10, "0" * 64))
msg = raised(kf.fetch, say=quiet, base_url=BASE, key=LINUX, replace=True)
check("a download that fails is said, and nothing installed", msg and "failed" in msg, msg)

section("replace")
use(LINUX, good)
new = kf.fetch(say=quiet, base_url=BASE, key=LINUX, replace=True)
check("replace downloads again and the new kernel is the one found",
      subprocess.run([str(new)], capture_output=True, text=True).stdout.strip() == "two", new)
check("  ...with no copy of the old one left",
      not list(kf.kernel_home().glob(".replaced-*")))
empty = b"#!/bin/sh\nexit 0\n"
(SERVE / "empty.AppImage").write_bytes(empty)
use(LINUX, kf.Asset("empty.AppImage", len(empty), hashlib.sha256(empty).hexdigest()))
msg = raised(kf.fetch, say=quiet, base_url=BASE, key=LINUX, replace=True)
check("an image that unpacks to no FreeCAD is said", msg and "could not be unpacked" in msg, msg)
check("  ...and the installed kernel is still the working one",
      subprocess.run([str(kf.command_in(kf.target_dir()))], capture_output=True,
                     text=True).stdout.strip() == "two")

section("the slim kernel first")


def slim_archive(name, body):
    """A .tar.xz holding squashfs-root/usr/bin/freecadcmd, a script of *body*."""
    import io
    import tarfile
    data = ("#!/bin/sh\n" + body).encode()
    info = tarfile.TarInfo("squashfs-root/usr/bin/freecadcmd")
    info.size, info.mode = len(data), 0o755
    with tarfile.open(SERVE / name, "w:xz") as tar:
        tar.addfile(info, io.BytesIO(data))
    raw = (SERVE / name).read_bytes()
    return kf.Asset(name, len(raw), hashlib.sha256(raw).hexdigest())


def says(program):
    return subprocess.run([str(program)], capture_output=True, text=True).stdout.strip()


use(LINUX, good)
kf.SLIM[LINUX] = slim_archive("slim.tar.xz", "echo READY slim\n")
said = []
got = kf.fetch(say=said.append, base_url=BASE, key=LINUX, replace=True)
check("where there is a slim kernel it is what is installed", says(got) == "READY slim"
      and not any("AppImage" in s for s in said), said)
check("  ...and `full` still gets FreeCAD's own",
      says(kf.fetch(say=quiet, base_url=BASE, key=LINUX, replace=True, full=True)) == "two")
for what, asset in (("does not start here", slim_archive("dead.tar.xz", "echo no >&2; exit 1\n")),
                    ("is not the file pinned", kf.Asset("slim.tar.xz", 5, "0" * 64)),
                    ("is not there", kf.Asset("gone.tar.xz", 10, "0" * 64))):
    kf.SLIM[LINUX] = asset
    said = []
    got = kf.fetch(say=said.append, base_url=BASE, key=LINUX, replace=True)
    check(f"one that {what} falls back to FreeCAD's own, and says so", says(got) == "two"
          and any("could not be used" in s for s in said), said)
check("  ...leaving nothing behind", sorted(p.name for p in kf.kernel_home().iterdir())
      == [kf.target_dir().name], sorted(p.name for p in kf.kernel_home().iterdir()))
kf.SLIM.clear()

section("disk space")
use(LINUX, good)
factor = kf.SPACE_FACTOR
kf.SPACE_FACTOR = 1e15
msg = raised(kf.fetch, say=quiet, base_url=BASE, key=LINUX, replace=True)
kf.SPACE_FACTOR = factor
check("too little free space is said before anything is downloaded",
      msg and "free in" in msg and not list(kf.kernel_home().glob("*.part")), msg)

section("remove")
said = []
check("remove deletes the kernel it unpacked", kf.remove(say=said.append)
      and not kf.target_dir().exists(), said)
mine = kf.kernel_home() / "someone-elses"
mine.mkdir()
check("  ...and nothing else in the folder", not kf.remove(say=quiet) and mine.is_dir())

section("the macOS route (a real disk image)")
if sys.platform != "darwin" or not shutil.which("hdiutil"):
    print("SKIP  hdiutil is macOS only")
else:
    src = TMP / "dmg-src"
    bin_dir = src / "FreeCAD.app" / "Contents" / "Resources" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "freecadcmd").write_text("#!/bin/sh\necho mac\n")
    (bin_dir / "freecadcmd").chmod(0o755)
    dmg = SERVE / "fake.dmg"
    made = subprocess.run(["hdiutil", "create", "-quiet", "-fs", "HFS+", "-volname", "FakeFreeCAD",
                           "-srcfolder", str(src), "-format", "UDZO", str(dmg)],
                          capture_output=True, text=True)
    if check("a small disk image is made", made.returncode == 0, made.stderr):
        data = dmg.read_bytes()
        key = ("darwin", "arm64")
        use(key, kf.Asset("fake.dmg", len(data), hashlib.sha256(data).hexdigest()))
        got = kf.fetch(say=quiet, base_url=BASE, key=key)
        check("FreeCAD.app is copied out of the image, where find_kernel looks",
              got and got.parts[-5:] == ("FreeCAD.app", "Contents", "Resources", "bin",
                                         "freecadcmd")
              and kf.target_dir() in got.parents
              and subprocess.run([str(got)], capture_output=True, text=True).stdout.strip() == "mac",
              got)
        mounted = subprocess.run(["hdiutil", "info"], capture_output=True, text=True).stdout
        check("  ...and the image is detached afterwards", "FakeFreeCAD" not in mounted
              and str(TMP) not in mounted)
        if sys.platform == "darwin":
            import kernel_client
            check("  ...and kernel_client.find_kernel finds it",
                  kernel_client.find_kernel() == got, kernel_client.find_kernel())

section("Windows: which machine")
import platform as _platform  # noqa: E402
REAL_PLATFORM, real_machine = sys.platform, _platform.machine
try:
    sys.platform = "win32"
    _platform.machine = lambda: "AMD64"
    check("Windows on AMD64 is ('win32', 'x86_64'), the pinned archive",
          kf.machine() == ("win32", "x86_64") and kf.asset_for() == win, kf.machine())
    _platform.machine = lambda: "ARM64"
    msg = raised(kf.asset_for)
    check("Windows on ARM is said (FreeCAD publishes no build), naming AI_CAD_KERNEL",
          kf.machine() == ("win32", "aarch64") and msg and "AI_CAD_KERNEL" in msg, msg)
finally:
    sys.platform, _platform.machine = REAL_PLATFORM, real_machine
check("Windows asks for more room: its archive unpacks to 5.5 times its size",
      kf.space_factor(("win32", "x86_64")) >= 6.5 and kf.space_factor(LINUX) == kf.SPACE_FACTOR)

section("Windows: the archive unpacked")
WIN = ("win32", "x86_64")
TOP = f"FreeCAD_{kf.RELEASE}-Windows-x86_64-py311"
LOCAL = TMP / "LocalAppData"
TOOLS = TMP / "tools"
TOOLS.mkdir()


def fake_unpacker(kind: str, marker: str) -> str:
    """A program that answers as Windows' tar.exe (`-xf A -C D`) or 7-Zip
    (`x -y -oD A`) would, laying out the archive's top folder."""
    if kind == "tar":
        dest = 'while [ $# -gt 0 ]; do [ "$1" = -C ] && D="$2"; shift; done'
    else:
        dest = 'for a in "$@"; do case "$a" in -o*) D="${a#-o}";; esac; done'
    path = TOOLS / f"fake-{kind}"
    path.write_text("#!/bin/sh\nPATH=/usr/bin:/bin\n" + dest + "\n"
                    f'mkdir -p "$D/{TOP}/bin" "$D/{TOP}/Mod"\n'
                    f'printf "{marker}" > "$D/{TOP}/bin/freecadcmd.exe"\n'
                    f'printf gmsh > "$D/{TOP}/bin/gmsh.exe"\n')
    path.chmod(0o755)
    return str(path)


archive = b"7z\xbc\xaf\x27\x1c not a real archive: the fake unpacker ignores it"
(SERVE / "fake-win.7z").write_bytes(archive)
fake_win = kf.Asset("fake-win.7z", len(archive), hashlib.sha256(archive).hexdigest())
saved_env = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "SYSTEMROOT", "PATH")}
REAL_WHICH = shutil.which


def host_which(cmd, *args, **kw):
    """`shutil.which` with sys.platform win32 reaches for Windows' own API; the
    PATH search is what is tested, so it runs as this host."""
    faked, sys.platform = sys.platform, REAL_PLATFORM
    try:
        return REAL_WHICH(cmd, *args, **kw)
    finally:
        sys.platform = faked


try:
    sys.platform = "win32"
    shutil.which = host_which
    os.environ["LOCALAPPDATA"] = str(LOCAL)
    os.environ.pop("SYSTEMROOT", None)
    os.environ["PATH"] = str(TOOLS)
    use(WIN, fake_win)
    check("the kernel goes under %LOCALAPPDATA%\\Athena\\kernel",
          kf.target_dir() == LOCAL / "Athena" / "kernel" / f"FreeCAD-{kf.RELEASE}", kf.target_dir())

    kf.SEVEN_ZIP_TOOL = ("tar", fake_unpacker("tar", "tar"))
    got = kf.fetch(say=quiet, base_url=BASE, key=WIN)
    check("with tar: the archive's top folder is dropped, so bin\\freecadcmd.exe is "
          "directly in FreeCAD-<release>",
          got == kf.target_dir() / "bin" / "freecadcmd.exe" and got.read_text() == "tar", got)
    check("  ...gmsh.exe is beside it, where the kernel looks",
          (kf.target_dir() / "bin" / "gmsh.exe").is_file())
    check("  ...nothing is left behind (download, staging, scratch)",
          sorted(p.name for p in kf.kernel_home().iterdir()) == [f"FreeCAD-{kf.RELEASE}"],
          sorted(p.name for p in kf.kernel_home().iterdir()))
    import kernel_client  # noqa: E402
    saved_search = kernel_client._SEARCH
    kernel_client._SEARCH = ()
    try:
        check("  ...and kernel_client.find_kernel finds it", kernel_client.find_kernel() == got,
              kernel_client.find_kernel())
    finally:
        kernel_client._SEARCH = saved_search

    kf.SEVEN_ZIP_TOOL = ("7z", fake_unpacker("7z", "seven"))
    got = kf.fetch(say=quiet, base_url=BASE, key=WIN, replace=True)
    check("with 7-Zip (`x -y -o<dir>`): the same layout, replacing the old one",
          got == kf.target_dir() / "bin" / "freecadcmd.exe" and got.read_text() == "seven", got)

    kf.SEVEN_ZIP_TOOL = None
    sysroot = TMP / "Windows"
    (sysroot / "System32").mkdir(parents=True)
    (sysroot / "System32" / "tar.exe").write_text("")
    os.environ["SYSTEMROOT"] = str(sysroot)
    (TOOLS / "7z").write_text("#!/bin/sh\n")
    (TOOLS / "7z").chmod(0o755)
    check("Windows' own System32\\tar.exe is chosen first (by path: a tar on PATH may be "
          "Git's GNU tar, which cannot read 7z)",
          kf.seven_zip_tool() == ("tar", str(sysroot / "System32" / "tar.exe")),
          kf.seven_zip_tool())
    os.environ.pop("SYSTEMROOT")
    check("  ...then 7z on PATH", kf.seven_zip_tool() == ("7z", str(TOOLS / "7z")),
          kf.seven_zip_tool())
    (TOOLS / "7z").unlink()
    os.environ["PATH"] = str(TMP / "nothing")
    check("  ...None when there is nothing", kf.seven_zip_tool() is None, kf.seven_zip_tool())
    msg = raised(kf.fetch, say=quiet, base_url=BASE, key=WIN, replace=True)
    check("with no unpacker it says what to install and how to do it by hand",
          msg and "7-Zip" in msg and "tar.exe" in msg and "AI_CAD_KERNEL" in msg, msg)
    check("  ...and the kernel that was there is untouched",
          (kf.target_dir() / "bin" / "freecadcmd.exe").read_text() == "seven")

    failing = TOOLS / "fails"
    failing.write_text("#!/bin/sh\necho 'Unrecognized archive format' >&2\nexit 1\n")
    failing.chmod(0o755)
    kf.SEVEN_ZIP_TOOL = ("tar", str(failing))
    msg = raised(kf.fetch, say=quiet, base_url=BASE, key=WIN, replace=True)
    check("an unpacker that fails is said with its own words",
          msg and "could not be unpacked" in msg and "Unrecognized archive format" in msg, msg)
    check("  ...and the installed kernel is still there",
          (kf.target_dir() / "bin" / "freecadcmd.exe").read_text() == "seven")

    bsdtar = None
    for k, v in saved_env.items():
        if k == "PATH" and v is not None:
            os.environ["PATH"] = v
    bsdtar = host_which("bsdtar")
    if not bsdtar:
        print("SKIP  a real .7z: this host has no bsdtar (libarchive), which makes one")
    else:
        src = TMP / "src7z"
        (src / TOP / "bin").mkdir(parents=True)
        (src / TOP / "bin" / "freecadcmd.exe").write_text("real")
        (src / TOP / "bin" / "ccx.exe").write_text("ccx")
        real7z = SERVE / "real.7z"
        made = subprocess.run([bsdtar, "--format", "7zip", "-cf", str(real7z), "-C", str(src), TOP],
                              capture_output=True, text=True)
        if check("a real .7z is made by libarchive", made.returncode == 0, made.stderr):
            data = real7z.read_bytes()
            use(WIN, kf.Asset("real.7z", len(data), hashlib.sha256(data).hexdigest()))
            kf.SEVEN_ZIP_TOOL = ("tar", bsdtar)
            got = kf.fetch(say=quiet, base_url=BASE, key=WIN, replace=True)
            check("  ...is unpacked by libarchive (what Windows' tar.exe is) to "
                  "FreeCAD-<release>/bin/freecadcmd.exe",
                  got == kf.target_dir() / "bin" / "freecadcmd.exe" and got.read_text() == "real"
                  and (kf.target_dir() / "bin" / "ccx.exe").is_file(), got)
    check("remove deletes the Windows kernel too", kf.remove(say=quiet)
          and not kf.target_dir().exists())
finally:
    sys.platform = REAL_PLATFORM
    shutil.which = REAL_WHICH
    kf.SEVEN_ZIP_TOOL = None
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

kf.ASSETS.clear()
kf.ASSETS.update(REAL_ASSETS)
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=42))
