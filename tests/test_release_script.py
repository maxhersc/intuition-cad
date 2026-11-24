"""gui/make-release.sh — the release build, driven with stand-ins for the Mac.

The script builds an Intuition-CAD.dmg that runs on a Mac that is not the one that
built it. It cannot run for real here (Swift, codesign, hdiutil, notarytool and
the FreeCAD image are all macOS), so the Mac-only commands are replaced by
small stubs that record how they were called, and the script's own logic runs
for real:

  * IT REFUSES TO GUESS. No URL, no SHA-256, a checksum that does not match
    (and the cached file is deleted), a notary profile without a real signing
    identity, a machine that is not an Apple silicon Mac: each stops with a
    sentence before anything is built.
  * WHAT IS IN THE APP. The pipeline (staged and precompiled), the Python, the
    kernel and the notices, in the layout `paths.py` and `Model.swift` read.
  * THE SIGNING ORDER. A library is signed before the bundle that holds it,
    and every bundle before the app; the app last. A signature on the outside
    that was made before the inside changed would not verify.
  * THE FLAGS. Ad hoc by default (`--sign -`, it runs here and nowhere else);
    with an identity, the hardened runtime, a timestamp and the entitlements
    file; notarization only when a profile is named, then stapled.

Not covered, and cannot be here: that the real tools accept these arguments,
that a real Mach-O verifies, that Apple accepts it. `gui/RELEASE.md` says so.
"""

import hashlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

BASH = shutil.which("bash")
if not BASH or not shutil.which("shasum") or not shutil.which("file"):
    print("SKIP  needs bash, shasum and file")
    raise SystemExit(0)

work = Path(tempfile.mkdtemp(prefix="athena-release-test-"))


def write(path: Path, text: str, mode: int = 0o755) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


def sandbox(name: str) -> Path:
    """A repository-shaped folder whose `gui/` has the real script and stubs
    for the Swift build and the disk image; `tools/` and requirements are the
    real ones."""
    box = work / name
    gui = box / "gui"
    (gui / "Resources").mkdir(parents=True)
    shutil.copy2(ROOT / "gui" / "make-release.sh", gui / "make-release.sh")
    for f in ("THIRD_PARTY_NOTICES.md", "release.entitlements"):
        shutil.copy2(ROOT / "gui" / "Resources" / f, gui / "Resources" / f)
    os.symlink(ROOT / "tools", box / "tools")
    os.symlink(ROOT / "requirements.txt", box / "requirements.txt")
    write(gui / "build-app.sh", """#!/bin/bash
[ "$1" = "--release" ] || { echo "build-app.sh without --release" >&2; exit 1; }
B="${ATHENA_BUILD_DIR:-build}"
mkdir -p "$B/Intuition CAD.app/Contents/MacOS" "$B/Intuition CAD.app/Contents/Resources"
echo x > "$B/Intuition CAD.app/Contents/MacOS/Intuition CAD"
chmod +x "$B/Intuition CAD.app/Contents/MacOS/Intuition CAD"
# Sparkle's framework and its helper bundle, with a real Mach-O header so
# `file` reports the helper's binary as one
X="$B/Intuition CAD.app/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Installer.xpc/Contents/MacOS"
mkdir -p "$X"
printf '\\317\\372\\355\\376\\f\\000\\000\\001\\000\\000\\000\\000\\006\\000\\000\\000' > "$X/Installer"
chmod +x "$X/Installer"
KEYS=""
if [ -n "$SU_FEED_URL" ] && [ -n "$SU_PUBLIC_ED_KEY" ] && [ -z "$STUB_NO_UPDATE_KEYS" ]; then
  KEYS="<key>SUFeedURL</key><string>$SU_FEED_URL</string><key>SUPublicEDKey</key><string>$SU_PUBLIC_ED_KEY</string>"
fi
cat > "$B/Intuition CAD.app/Contents/Info.plist" <<PLIST
<plist><dict>
  <key>CFBundleShortVersionString</key><string>0.2</string>
  <key>CFBundleVersion</key><string>${STUB_BUILD:-3}</string>
  $KEYS
</dict></plist>
PLIST
""")
    write(gui / "make-dmg.sh", """#!/bin/bash
[ "$1" = "--prebuilt" ] || { echo "make-dmg.sh built the app again" >&2; exit 1; }
B="${ATHENA_BUILD_DIR:-build}"
[ -d "$B/Intuition CAD.app" ] || exit 1
echo dmg > "$B/Intuition-CAD.dmg"
""")
    return box


def stubs(box: Path) -> Path:
    """The macOS commands, as scripts that record their arguments."""
    bin_ = box / "stubs"
    log = box / "calls.log"
    log.touch()
    write(bin_ / "uname", """#!/bin/bash
case "$1" in -s) echo "${STUB_OS:-Darwin}";; -m) echo arm64;; *) echo Darwin;; esac
""")
    write(bin_ / "codesign", f"""#!/bin/bash
echo "codesign $* ::: ${{!#}}" >> "{log}"
case "$*" in *--verify*) exit 0;; esac
if [ "$STUB_CODESIGN" = detritus-once ] && [ ! -f "{box}/failed-once" ]; then
  touch "{box}/failed-once"
  echo "x: resource fork, Finder information, or similar detritus not allowed" >&2
  exit 1
fi
if [ "$STUB_CODESIGN" = detritus-always ]; then
  echo "x: resource fork, Finder information, or similar detritus not allowed" >&2
  exit 1
fi
if [ "$STUB_CODESIGN" = refuse ]; then echo "x: some other refusal" >&2; exit 1; fi
exit 0
""")
    write(bin_ / "hdiutil", f"""#!/bin/bash
echo "hdiutil $*" >> "{log}"
if [ "$1" = attach ]; then
  while [ $# -gt 0 ]; do [ "$1" = -mountpoint ] && M="$2"; shift; done
  mkdir -p "$M/FreeCAD.app/Contents/Resources/bin"
  printf '#!/bin/sh\\nexit 0\\n' > "$M/FreeCAD.app/Contents/Resources/bin/freecadcmd"
  chmod +x "$M/FreeCAD.app/Contents/Resources/bin/freecadcmd"
  mkdir -p "$M/FreeCAD.app/Contents/Frameworks/Fake.framework/Versions/A"
  echo "LIST OF PACKAGES:" > "$M/FreeCAD.app/Contents/packages.txt"
  echo plist > "$M/FreeCAD.app/Contents/Info.plist"
  mkdir -p "$M/FreeCAD.app/Contents/Library/QuickLook/Fake.qlgenerator/Contents/MacOS"
  # a library, with a real Mach-O header so `file` reports it as one
  printf '\\317\\372\\355\\376\\f\\000\\000\\001\\000\\000\\000\\000\\006\\000\\000\\000' > "$M/FreeCAD.app/Contents/Resources/libfake.dylib"
fi
exit 0
""")
    write(bin_ / "ditto", f"""#!/bin/bash
echo "ditto $*" >> "{log}"
cp -a "$1" "$2"
""")
    for name in ("xcrun", "spctl", "xattr", "chflags"):
        write(bin_ / name, f"""#!/bin/bash
echo "{name} $*" >> "{log}"
exit 0
""")
    return bin_


SIG = "dGVzdC1zaWduYXR1cmUtMDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDEyMzQ1Njc4OTAxMjM0NTY3OA=="
UPDATES = {
    "SU_FEED_URL": "https://github.com/someone/releases/releases/latest/download/appcast.xml",
    "SU_PUBLIC_ED_KEY": "cHVibGljLWtleS1mb3ItdGhlLXRlc3Q=",
    "UPDATE_DOWNLOAD_URL": "https://github.com/someone/releases/releases/download/v{version}/Intuition-CAD.dmg",
}


def sign_update_stub(box: Path) -> Path:
    """Sparkle's `sign_update`: prints what it prints for a file it signed."""
    return write(box / "stubs" / "sign_update", f"""#!/bin/bash
echo "sign_update $*" >> "{box}/calls.log"
echo 'sparkle:edSignature="{SIG}" length="12345"'
""")


def tarball(path: Path) -> str:
    """A stand-in for a python-build-standalone tarball: `python/bin/python3`
    runs this machine's interpreter, with pip and the requirements check
    pretended."""
    script = f"""#!/bin/sh
if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then exit 0; fi
case "$*" in *prompt_toolkit*|*get_fusion_state*) exit 0;; esac
exec "{sys.executable}" "$@"
"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = script.encode()
        info = tarfile.TarInfo("python/bin/python3")
        info.size = len(data)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(data))
        for d in ("python/lib/python3.14/test", "python/lib/python3.14/site-packages/pkg/tests"):
            di = tarfile.TarInfo(d)
            di.type = tarfile.DIRTYPE
            di.mode = 0o755
            tf.addfile(di)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())
    return hashlib.sha256(buf.getvalue()).hexdigest()


def prepare(name: str):
    box = sandbox(name)
    bin_ = stubs(box)
    cache = box / "gui" / "build" / "release-cache"
    py_sha = tarball(cache / "python.tar.gz")
    fc = cache / "FreeCAD.dmg"
    fc.write_bytes(b"not a real disk image")
    fc_sha = hashlib.sha256(fc.read_bytes()).hexdigest()
    env = {
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "HOME": str(box / "home"),
        "PYTHON_URL": "https://example.invalid/python.tar.gz",
        "PYTHON_SHA256": py_sha,
        "FREECAD_URL": "https://example.invalid/FreeCAD.dmg",
        "FREECAD_SHA256": fc_sha,
        "PYTHONDONTWRITEBYTECODE": "",
    }
    return box, env


def run(box: Path, env: dict, *args: str, extra: dict | None = None):
    full = {**{k: v for k, v in os.environ.items()
               if k not in ("SIGN_ID", "NOTARY_PROFILE", "AI_CAD_RUNTIME_DIR", "SU_FEED_URL",
                            "SU_PUBLIC_ED_KEY", "UPDATE_DOWNLOAD_URL", "SPARKLE_SIGN_UPDATE",
                            "RELEASE_NOTES")},
            **env, **(extra or {})}
    return subprocess.run([BASH, str(box / "gui" / "make-release.sh"), *args],
                          cwd=box / "gui", env=full, capture_output=True,
                          text=True, timeout=300)


def calls(box: Path) -> list[str]:
    return (box / "calls.log").read_text().splitlines()


try:
    # ── it refuses to guess ──────────────────────────────────────────────────
    section("refusals, before anything is built")
    box, env = prepare("refuse")
    r = run(box, env, extra={"PYTHON_URL": ""})
    check("no PYTHON_URL stops it", r.returncode != 0 and "PYTHON_URL" in r.stderr, r.stderr[-200:])
    r = run(box, {k: v for k, v in env.items() if k != "FREECAD_SHA256"})
    check("no FREECAD_SHA256 stops it", r.returncode != 0 and "FREECAD_SHA256" in r.stderr, r.stderr[-200:])
    r = run(box, env, extra={"NOTARY_PROFILE": "p"})
    check("a notary profile without a signing identity is refused",
          r.returncode != 0 and "SIGN_ID" in r.stderr, r.stderr[-200:])
    r = run(box, env, extra={"STUB_OS": "Linux"})
    check("a machine that is not a Mac is refused",
          r.returncode != 0 and "Apple silicon" in r.stderr, r.stderr[-200:])
    r = run(box, env, "--bogus")
    check("an unknown option is refused", r.returncode == 2 and "--bogus" in r.stderr)
    check("none of that built anything", not (box / "gui" / "build" / "Intuition CAD.app").exists())

    section("a checksum that does not match")
    box, env = prepare("badsum")
    r = run(box, env, extra={"PYTHON_SHA256": "0" * 64})
    check("it stops", r.returncode != 0 and "SHA-256" in r.stderr, r.stderr[-200:])
    check("and removes the file it will not trust",
          not (box / "gui" / "build" / "release-cache" / "python.tar.gz").exists())

    # ── a full ad-hoc run ────────────────────────────────────────────────────
    section("a full run, signed ad hoc")
    box, env = prepare("adhoc")
    r = run(box, env)
    check("it succeeds", r.returncode == 0, (r.stdout + r.stderr)[-600:])
    app = box / "gui" / "build" / "Intuition CAD.app"
    res = app / "Contents" / "Resources"
    for rel in ("athena/gui_bridge.py", "athena/paths.py", "athena/kernel/main.py",
                "athena/bundle.json", "python/bin/python3",
                "kernel/FreeCAD.app/Contents/Resources/bin/freecadcmd",
                "THIRD_PARTY_NOTICES.md"):
        check(f"the app has {rel}", (res / rel).exists())
    check("the pipeline is precompiled by the bundled Python",
          any((res / "athena" / "__pycache__").glob("gui_bridge.*.pyc")))
    check("the standard library's tests were removed",
          not (res / "python" / "lib" / "python3.14" / "test").exists())
    check("but a package's own tests folder was not",
          (res / "python" / "lib" / "python3.14" / "site-packages" / "pkg" / "tests").is_dir())
    dmg = box / "gui" / "build" / "Intuition-CAD-0.2.dmg"
    check("the image is named for the version", dmg.is_file())
    check("with a checksum file beside it",
          (box / "gui" / "build" / "Intuition-CAD-0.2.dmg.sha256").read_text().split()[0]
          == hashlib.sha256(dmg.read_bytes()).hexdigest())
    check("and says it is signed ad hoc and will not run on another Mac",
          "ad hoc" in r.stdout and "Gatekeeper" in r.stdout)

    log = calls(box)
    signs = [c for c in log if c.startswith("codesign") and "--verify" not in c]
    targets = [c.split(" ::: ")[-1] for c in signs]

    def at(suffix):
        return next((i for i, t in enumerate(targets) if t.endswith(suffix)), -1)

    lib, fc_app, main_app = at("libfake.dylib"), at("FreeCAD.app"), at("Intuition CAD.app")
    framework = at("Fake.framework")
    check("the library inside the kernel is signed", lib >= 0)
    check("the library is signed before the kernel's app", 0 <= lib < fc_app)
    check("a framework nested in the kernel's app is signed before that app",
          0 <= framework < fc_app)
    ql = at("Fake.qlgenerator")
    check("a plugin bundle nested in the kernel's app (QuickLook) is signed before that app",
          0 <= ql < fc_app)
    check("the kernel's app is signed before Intuition CAD.app", 0 <= fc_app < main_app)
    check("Intuition CAD.app is signed last", main_app == len(targets) - 1)
    inst_bin, inst_xpc, sparkle_fw = at("Installer"), at("Installer.xpc"), at("Sparkle.framework")
    check("Sparkle's helper is signed, binary then bundle then framework then the app",
          0 <= inst_bin < inst_xpc < sparkle_fw < main_app, str((inst_bin, inst_xpc, sparkle_fw, main_app)))
    check("ad hoc means `--sign -` and no hardened runtime",
          all("--sign -" in c and "--options" not in c for c in signs))
    check("the signature is verified", any("--verify" in c and "--strict" in c for c in log))
    check("nothing is notarized", not any(c.startswith("xcrun") for c in log))
    check("the kernel image was mounted read-only and let go",
          any(c.startswith("hdiutil attach") and "-readonly" in c for c in log)
          and any(c.startswith("hdiutil detach") for c in log))
    kapp = box / "gui" / "build" / "Intuition CAD.app" / "Contents" / "Resources" / "kernel" / "FreeCAD.app" / "Contents"
    check("a loose file in the kernel app's Contents moves to Resources (codesign refuses it there)",
          not (kapp / "packages.txt").exists() and (kapp / "Resources" / "packages.txt").is_file())
    flags = next((i for i, c in enumerate(log) if c.startswith("chflags -R nohidden")), -1)
    check("the hidden flag is cleared from the app before the first signature "
          "(an HFS+ image turns it into Finder information)",
          0 <= flags < next((i for i, c in enumerate(log) if c.startswith("codesign")), -1)
          and log[flags].endswith("Intuition CAD.app"))
    check("and Info.plist stays where it is", (kapp / "Info.plist").is_file())
    check("the kernel was copied with ditto", any(c.startswith("ditto") for c in log))
    # codesign refuses a bundle with Finder information on it (iCloud adds it
    # to ~/Documents); the first real run died on exactly that.
    strips = [i for i, c in enumerate(log) if c.startswith("xattr -cr")]
    first_sign = next((i for i, c in enumerate(log) if c.startswith("codesign")), -1)
    check("extended attributes are stripped from the app before the first signature",
          bool(strips) and 0 <= strips[0] < first_sign and strips[0] >= 0
          and log[strips[0]].endswith("Intuition CAD.app"))

    section("the upload folder, with automatic updates not configured")
    up = box / "gui" / "build" / "upload"
    check("it holds the image under the name the site and app use", (up / "Intuition-CAD.dmg").is_file())
    check("its checksum is of that file",
          (up / "Intuition-CAD.dmg.sha256").read_text().split()[0]
          == hashlib.sha256((up / "Intuition-CAD.dmg").read_bytes()).hexdigest())
    check("and there is no appcast, and the output says why",
          not (up / "appcast.xml").exists() and "updates are not configured" in r.stdout)

    section("automatic updates configured")
    box, env = prepare("updates")
    sign_update_stub(box)
    notes = "Fixes <one> thing & another."
    r = run(box, env, extra={**UPDATES, "SPARKLE_SIGN_UPDATE": str(box / "stubs" / "sign_update"),
                             "RELEASE_NOTES": notes})
    check("it succeeds", r.returncode == 0, (r.stdout + r.stderr)[-500:])
    up = box / "gui" / "build" / "upload"
    check("the upload folder holds the image, its checksum and the appcast",
          sorted(p.name for p in up.iterdir()) == ["Intuition-CAD.dmg", "Intuition-CAD.dmg.sha256", "appcast.xml"],
          str(sorted(p.name for p in up.iterdir())))
    feed = ET.parse(up / "appcast.xml").getroot()
    sp = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
    item = feed.find("channel/item")
    enc = item.find("enclosure")
    check("the feed names the version and the build number the app was built with",
          item.find(sp + "shortVersionString").text == "0.2" and item.find(sp + "version").text == "3")
    check("the download address has the version in it and no placeholder left",
          enc.get("url") == "https://github.com/someone/releases/releases/download/v0.2/Intuition-CAD.dmg",
          enc.get("url"))
    check("the signature and length are the ones sign_update printed",
          enc.get(sp + "edSignature") == SIG and enc.get("length") == "12345")
    check("the release notes are in, escaped", "&lt;one&gt;" in item.find("description").text)
    signed = [c for c in calls(box) if c.startswith("sign_update")]
    check("sign_update was run once, on the image in the upload folder",
          len(signed) == 1 and signed[0].endswith("upload/Intuition-CAD.dmg"), str(signed))
    check("the app was built with the feed and the key",
          UPDATES["SU_FEED_URL"] in (box / "gui" / "build" / "Intuition CAD.app" / "Contents" / "Info.plist").read_text())

    section("automatic updates configured wrongly")
    box, env = prepare("halfconf")
    r = run(box, env, extra={"SU_FEED_URL": UPDATES["SU_FEED_URL"]})
    check("a half-filled configuration is refused before anything is built",
          r.returncode != 0 and "half filled in" in r.stderr and not (box / "gui" / "build" / "Intuition CAD.app").exists(),
          r.stderr[-300:])
    box, env = prepare("nosigner")
    r = run(box, env, extra={**UPDATES})
    check("with no sign_update the update cannot be published, and it says what to set",
          r.returncode != 0 and "SPARKLE_SIGN_UPDATE" in r.stderr, r.stderr[-300:])
    box, env = prepare("nokeys")
    sign_update_stub(box)
    r = run(box, env, extra={**UPDATES, "SPARKLE_SIGN_UPDATE": str(box / "stubs" / "sign_update"),
                             "STUB_NO_UPDATE_KEYS": "1"})
    check("an app built without the feed and key is refused, not published",
          r.returncode != 0 and "without its update feed and key" in r.stderr, r.stderr[-300:])
    box, env = prepare("badbuild")
    r = run(box, env, extra={"STUB_BUILD": "3.1"})
    check("a build number that is not a whole number is refused",
          r.returncode != 0 and "build number" in r.stderr, r.stderr[-300:])

    section("--no-kernel")
    box, env = prepare("nokernel")
    no_freecad = {k: v for k, v in env.items() if not k.startswith("FREECAD_")}
    r = run(box, no_freecad, "--no-kernel", "--no-dmg")
    check("it succeeds without any FreeCAD variable", r.returncode == 0, (r.stdout + r.stderr)[-400:])
    check("there is no kernel folder", not (box / "gui" / "build" / "Intuition CAD.app" / "Contents" / "Resources" / "kernel").exists())
    check("and no image was asked for", not list((box / "gui" / "build").glob("*.dmg")))
    check("no image was mounted", not any(c.startswith("hdiutil") for c in calls(box)))

    # ── a synced folder (iCloud) puts Finder information back ────────────────
    section("the seal is checked after everything has run")
    text = (ROOT / "gui" / "make-release.sh").read_text()
    kernel_run = text.index('"$KBIN" --version')
    check("the smoke test starts the real kernel through the bundled Python",
          "llm.get_fusion_state()" in text)
    check("the kernel is started with its bytecode cache outside the app",
          'PYTHONPYCACHEPREFIX="$SMOKE/pycache" "$KBIN"' in text)
    check("the last signature check comes after the kernel ran (it writes files when it starts)",
          text.rindex("codesign --verify --deep --strict") > kernel_run)

    section("codesign refusing for detritus")
    box, env = prepare("detritus")
    r = run(box, env, "--no-kernel", "--no-dmg", extra={"STUB_CODESIGN": "detritus-once"})
    check("one refusal for detritus is stripped and retried", r.returncode == 0, (r.stdout + r.stderr)[-400:])
    log = calls(box)
    check("the attributes were stripped again after it",
          sum(c.startswith("xattr -cr") for c in log) >= 2)
    box, env = prepare("detritusalways")
    r = run(box, env, "--no-kernel", "--no-dmg", extra={"STUB_CODESIGN": "detritus-always"})
    check("a refusal that never ends stops, and points at ATHENA_BUILD_DIR",
          r.returncode != 0 and "ATHENA_BUILD_DIR" in r.stderr, r.stderr[-300:])
    box, env = prepare("refused")
    r = run(box, env, "--no-kernel", "--no-dmg", extra={"STUB_CODESIGN": "refuse"})
    check("any other refusal is final, not retried",
          r.returncode != 0 and "some other refusal" in r.stderr
          and sum(c.startswith("codesign") and "--verify" not in c for c in calls(box)) == 1,
          r.stderr[-300:])

    section("ATHENA_BUILD_DIR")
    box, env = prepare("builddir")
    elsewhere = box / "elsewhere"
    # the downloads are cached under the build folder, so seed this one's
    shutil.copytree(box / "gui" / "build" / "release-cache", elsewhere / "release-cache")
    r = run(box, env, "--no-kernel", extra={"ATHENA_BUILD_DIR": str(elsewhere)})
    check("the app, its image and the checksum are built there",
          r.returncode == 0 and (elsewhere / "Intuition CAD.app").is_dir()
          and (elsewhere / "Intuition-CAD-0.2.dmg").is_file()
          and (elsewhere / "Intuition-CAD-0.2.dmg.sha256").is_file(), (r.stdout + r.stderr)[-400:])
    check("and nothing is built in the checkout's own build folder",
          not (box / "gui" / "build" / "Intuition CAD.app").exists()
          and not list((box / "gui" / "build").glob("*.dmg")))
    r = run(box, env, "--no-kernel", extra={"ATHENA_BUILD_DIR": "relative/dir"})
    check("a relative one is refused", r.returncode != 0 and "absolute" in r.stderr, r.stderr[-200:])

    # ── signed and notarized ─────────────────────────────────────────────────
    section("a Developer ID and a notary profile")
    box, env = prepare("notarize")
    r = run(box, env, extra={"SIGN_ID": "Developer ID Application: Test (ABC123)",
                             "NOTARY_PROFILE": "athena-notary"})
    check("it succeeds", r.returncode == 0, (r.stdout + r.stderr)[-400:])
    log = calls(box)
    signs = [c for c in log if c.startswith("codesign") and "--verify" not in c]
    check("every signature uses the identity, the hardened runtime and a timestamp",
          signs and all("Developer ID Application: Test (ABC123)" in c and "--options runtime" in c
                        and "--timestamp" in c for c in signs[:-1] if "dmg" not in c))
    check("with the entitlements file",
          any("--entitlements" in c and c.endswith("release.entitlements") or "release.entitlements" in c
              for c in signs))
    check("the image itself is signed", any(c.split(" ::: ")[-1].endswith("Intuition-CAD-0.2.dmg") for c in signs))
    submit = next((i for i, c in enumerate(log) if c.startswith("xcrun notarytool submit")), -1)
    staple = next((i for i, c in enumerate(log) if c.startswith("xcrun stapler staple")), -1)
    check("it is submitted with the profile and waits",
          submit >= 0 and "--keychain-profile athena-notary" in log[submit] and "--wait" in log[submit])
    check("then stapled, after the submission", staple > submit >= 0)
    check("then assessed by Gatekeeper", any(c.startswith("spctl --assess") for c in log))
    check("no notarization note is printed", "not notarized" not in r.stdout)

    box, env = prepare("signednotary")
    r = run(box, env, "--no-kernel", extra={"SIGN_ID": "Developer ID Application: Test (ABC123)"})
    check("a signed image with no profile says it is not notarized",
          r.returncode == 0 and "not notarized" in r.stdout, r.stdout[-300:])
finally:
    for p in [work, *work.rglob("*")]:
        try:
            p.chmod(p.stat().st_mode | stat.S_IWUSR)
        except OSError:
            pass
    shutil.rmtree(work, ignore_errors=True)

# The real build-app.sh (the run above uses a stand-in): Sparkle's licence is read-only in
# the SwiftPM checkout, and a read-only file in the bundle stopped `xattr -cr` in the signing
# step with "Permission denied" on the first real release run.
real_build = (Path(__file__).resolve().parent.parent / "gui" / "build-app.sh").read_text()
lic = real_build.find('cp .build/checkouts/Sparkle/LICENSE "$APP/Contents/Resources/Sparkle-LICENSE.txt"')
check("build-app.sh makes the copied Sparkle licence writable straight after copying it",
      lic >= 0 and 'chmod u+w "$APP/Contents/Resources/Sparkle-LICENSE.txt"' in real_build[lic:lic + 400])

raise SystemExit(report(min_checks=77))
