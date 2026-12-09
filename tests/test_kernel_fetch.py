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
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="intuition-cad-fetch-"))
HOME = TMP / "home"
HOME.mkdir()
os.environ["HOME"] = str(HOME)          # before paths / kernel_client are imported
os.environ.pop("AI_CAD_KERNEL", None)

from _harness import check, report, section  # noqa: E402

import kernel_fetch as kf  # noqa: E402

REAL_ASSETS = dict(kf.ASSETS)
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
check("four platforms are pinned: macOS arm64 and x86_64, Linux x86_64 and aarch64",
      set(REAL_ASSETS) == {("darwin", "arm64"), ("darwin", "x86_64"),
                           ("linux", "x86_64"), ("linux", "aarch64")}, sorted(REAL_ASSETS))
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
msg = raised(kf.asset_for, ("win32", "x86_64"))
check("an unknown platform is said, naming the ones it runs on and AI_CAD_KERNEL",
      msg and "macOS" in msg and "Linux" in msg and "AI_CAD_KERNEL" in msg, msg)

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

kf.ASSETS.clear()
kf.ASSETS.update(REAL_ASSETS)
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=25))
