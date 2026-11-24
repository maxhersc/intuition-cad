#!/bin/bash
# Build a release Intuition-CAD.dmg that runs on a Mac that is not this one.
#
#   gui/make-release.sh [--no-kernel] [--no-dmg]
#
# What `build-app.sh` makes only works beside this checkout: it writes the
# checkout's path and this Mac's python3 into the app. A release carries both:
#
#   Intuition CAD.app/Contents/Resources/
#       athena/    the Python half (tools/stage_bundle.py), precompiled
#       python/    a relocatable Python with requirements.txt installed
#       kernel/    FreeCAD.app, Intuition CAD's CAD kernel (skipped by --no-kernel)
#
# and the person needs nothing but their own Anthropic key (Settings > Models).
# See gui/RELEASE.md for the inputs, what is checked and what is NOT (nothing
# here has been run on a Mac yet).
#
# Inputs, all environment variables. The downloads are named by YOU with their
# SHA-256, never guessed: the script refuses to run on a file that does not
# match.
#
#   PYTHON_URL / PYTHON_SHA256   a python-build-standalone `install_only`
#                                tarball for aarch64-apple-darwin
#   FREECAD_URL / FREECAD_SHA256 FreeCAD 1.1's macOS (Apple silicon) disk image
#                                (not needed with --no-kernel)
#   SIGN_ID                      a "Developer ID Application: ..." identity.
#                                Unset, everything is signed ad hoc ("-"): it
#                                runs here, but Gatekeeper blocks it elsewhere.
#   SPARKLE_SIGN_UPDATE          the path of Sparkle's `sign_update` tool, when
#                                gui/update.conf is filled in (automatic updates:
#                                gui/RELEASE.md, "Updates"). It signs the disk
#                                image with the key in your Keychain.
#   RELEASE_NOTES                optional plain text shown in the update window.
#   NOTARY_PROFILE               a `xcrun notarytool store-credentials` profile.
#                                Set, the DMG is notarized and stapled (needs
#                                SIGN_ID).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$HERE"

KERNEL=1
DMG=1
for arg in "$@"; do
  case "$arg" in
    --no-kernel) KERNEL=0 ;;
    --no-dmg) DMG=0 ;;
    -h|--help) awk 'NR>1 && /^#/ { sub(/^# ?/, ""); print; next } NR>1 { exit }' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

: "${PYTHON_URL:?set PYTHON_URL (see gui/RELEASE.md)}"
: "${PYTHON_SHA256:?set PYTHON_SHA256}"
if (( KERNEL )); then
  : "${FREECAD_URL:?set FREECAD_URL, or pass --no-kernel}"
  : "${FREECAD_SHA256:?set FREECAD_SHA256}"
fi
SIGN_ID="${SIGN_ID:--}"
SU_FEED_URL="${SU_FEED_URL:-}"
SU_PUBLIC_ED_KEY="${SU_PUBLIC_ED_KEY:-}"
UPDATE_DOWNLOAD_URL="${UPDATE_DOWNLOAD_URL:-}"
if [[ -f "$HERE/update.conf" && -z "$SU_FEED_URL$SU_PUBLIC_ED_KEY$UPDATE_DOWNLOAD_URL" ]]; then
  # shellcheck disable=SC1091
  source "$HERE/update.conf"
fi
UPDATES=0
if [[ -n "$SU_FEED_URL" && -n "$SU_PUBLIC_ED_KEY" && -n "$UPDATE_DOWNLOAD_URL" ]]; then UPDATES=1; fi
if [[ -n "$SU_FEED_URL$SU_PUBLIC_ED_KEY$UPDATE_DOWNLOAD_URL" ]] && (( ! UPDATES )); then
  die "gui/update.conf is half filled in: SU_FEED_URL, SU_PUBLIC_ED_KEY and UPDATE_DOWNLOAD_URL are all needed, or none"
fi
NOTARY_PROFILE="${NOTARY_PROFILE:-}"
if [[ -n "$NOTARY_PROFILE" && "$SIGN_ID" == "-" ]]; then
  die "NOTARY_PROFILE needs SIGN_ID: Apple does not notarize ad-hoc signatures"
fi
if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  die "build on an Apple silicon Mac: the bundled Python and FreeCAD are arm64 and are run here to check them"
fi

# Where everything is built, signed and left. NOT a folder that iCloud (Desktop
# and Documents), Dropbox or the like syncs: such a service puts Finder
# information back on the app as fast as it is removed, and a bundle that has it
# cannot be signed or verified. Set ATHENA_BUILD_DIR to a folder that is not
# synced, for example ~/Library/Caches/Athena-release.
BUILD="${ATHENA_BUILD_DIR:-$HERE/build}"
case "$BUILD" in /*) ;; *) die "ATHENA_BUILD_DIR must be an absolute path" ;; esac
export ATHENA_BUILD_DIR="$BUILD"
CACHE="$BUILD/release-cache"
APP="$BUILD/Intuition CAD.app"
RES="$APP/Contents/Resources"
mkdir -p "$CACHE"

# fetch URL SHA256 -> prints the cached file's path. A file already in the
# cache is checked again, so a corrupted or swapped one is never used.
fetch() {
  local url="$1" sha="$2" file="$CACHE/${1##*/}"
  if [[ ! -f "$file" ]]; then
    echo "downloading $url" >&2
    curl -fL --retry 3 -o "$file.part" "$url" >&2
    mv "$file.part" "$file"
  fi
  if ! echo "$sha  $file" | shasum -a 256 -c - >/dev/null 2>&1; then
    rm -f "$file"
    die "$file does not match the SHA-256 you gave (removed it)"
  fi
  echo "$file"
}

step "1/6  The app (Swift, unsigned)"
./build-app.sh --release

step "2/6  A relocatable Python with the requirements installed"
TARBALL="$(fetch "$PYTHON_URL" "$PYTHON_SHA256")"
rm -rf "$RES/python"
mkdir -p "$RES/python"
tar -xzf "$TARBALL" -C "$RES/python" --strip-components=1
PY="$RES/python/bin/python3"
[[ -x "$PY" ]] || die "no bin/python3 in $PYTHON_URL (it must be an install_only tarball)"
# Binary wheels only: a release is never built from source on this Mac, so
# what ships is what the index published.
"$PY" -m pip install --quiet --no-cache-dir --only-binary=:all: -r "$ROOT/requirements.txt"
# What the bundle does not need: the standard library's own tests and GUI,
# directly under lib/python3.x (never inside site-packages).
find "$RES/python/lib" -mindepth 2 -maxdepth 2 -type d \
  \( -name test -o -name idlelib -o -name tkinter -o -name turtledemo \) \
  -exec rm -rf {} + 2>/dev/null || true
# The interpreter's own bytecode, all of it, before signing: the tarball ships
# the standard library without it, so Python would write it on first run, into
# a sealed app (a signature that no longer verifies). unchecked-hash, as for the
# pipeline: the files never change after this.
"$PY" -m compileall -q --invalidation-mode unchecked-hash "$RES/python/lib"
"$PY" -c "import anthropic, openai, dotenv, rich, certifi, PIL, prompt_toolkit" \
  || die "the bundled Python is missing a requirement"
"$PY" -c "import ssl; ssl.create_default_context()" || die "the bundled Python has no TLS"

step "3/6  The pipeline, precompiled by that Python"
"$PY" "$ROOT/tools/stage_bundle.py" "$RES/athena" --precompile "$PY"

if (( KERNEL )); then
  step "4/6  The CAD kernel (FreeCAD)"
  IMAGE="$(fetch "$FREECAD_URL" "$FREECAD_SHA256")"
  MOUNT="$(mktemp -d /tmp/athena-freecad.XXXXXX)"
  hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT" "$IMAGE" >/dev/null
  trap 'hdiutil detach "$MOUNT" -quiet >/dev/null 2>&1 || true' EXIT
  SRC="$(find "$MOUNT" -maxdepth 2 -name 'FreeCAD*.app' -prune | head -1)"
  [[ -n "$SRC" ]] || die "no FreeCAD.app in $FREECAD_URL"
  rm -rf "$RES/kernel"
  mkdir -p "$RES/kernel"
  # ditto, not cp: FreeCAD's frameworks are full of symlinks.
  ditto "$SRC" "$RES/kernel/$(basename "$SRC")"
  # codesign takes a loose file in a bundle's Contents folder (FreeCAD ships
  # packages.txt there) for unsigned code and refuses to sign the app. Only
  # Info.plist and PkgInfo belong there; the rest is data, so it moves to
  # Resources, where it is sealed like any other resource.
  KAPP="$RES/kernel/$(basename "$SRC")"
  for f in "$KAPP"/Contents/*; do
    if [[ -f "$f" && "$(basename "$f")" != "Info.plist" && "$(basename "$f")" != "PkgInfo" ]]; then
      mv "$f" "$KAPP/Contents/Resources/"
    fi
  done
  # Bytecode, before signing, with FreeCAD's own Python (3.11, so not the
  # bundled 3.14 that compiled the pipeline). FreeCAD imports a good deal
  # (its Python lib, its Mod/ folders, our kernel/main.py) BEFORE kernel/main.py
  # can point sys.pycache_prefix away from the app, and every module without a
  # .pyc would be written into the sealed bundle on first run. A file that does
  # not compile is not a reason to stop here: the signature check after the
  # kernel has run (step 6) is the real test.
  "$KAPP/Contents/Resources/bin/python" -m compileall -q --invalidation-mode unchecked-hash \
    "$KAPP/Contents/Resources/lib/python3.11" "$KAPP/Contents/Resources/Mod" \
    "$RES/athena/kernel" >/dev/null 2>&1 || true
  hdiutil detach "$MOUNT" -quiet
  trap - EXIT
else
  step "4/6  The CAD kernel: skipped (--no-kernel). The person must supply one."
fi
cp Resources/THIRD_PARTY_NOTICES.md "$RES/THIRD_PARTY_NOTICES.md"

step "5/6  Sign, inside out"
ENT="$HERE/Resources/release.entitlements"
if [[ "$SIGN_ID" == "-" ]]; then
  FLAGS=(--force --sign -)
else
  FLAGS=(--force --sign "$SIGN_ID" --options runtime --timestamp --entitlements "$ENT")
fi
# codesign refuses a bundle carrying Finder information, a resource fork or
# similar "detritus" (extended attributes), and a build folder that iCloud or
# another File Provider syncs (~/Documents) adds them to directories. Strip
# them all first; nothing in a release needs one.
xattr -cr "$APP"
# The BSD "hidden" flag too: files copied out of a checkout can carry it (iCloud
# sets it), and a disk image is HFS+, which turns it into Finder information on
# every such file, so the app inside the image no longer verifies. Nothing in a
# release is meant to be hidden.
chflags -R nohidden "$APP"
# ...and again, and again if need be: a synced folder puts them back within
# moments of every change, including the change a signature makes. So a
# refusal for detritus strips and retries; any other refusal is final.
sign() {
  local target="$1" try err
  err="$(mktemp /tmp/athena-codesign.XXXXXX)"
  for try in 1 2 3 4 5; do
    if codesign "${FLAGS[@]}" "$target" >/dev/null 2>"$err"; then rm -f "$err"; return 0; fi
    grep -q "detritus" "$err" || break
    xattr -cr "$APP"
  done
  cat "$err" >&2; rm -f "$err"
  die "codesign refused $target (if it says detritus, $BUILD is in a folder that iCloud or another service syncs: set ATHENA_BUILD_DIR to one that is not, e.g. ~/Library/Caches/Athena-release)"
}
# 1. every Mach-O file, deepest first (a library before what loads it);
# 2. every nested bundle, deepest first; 3. the app.
find "$APP" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print0 \
  | while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then echo "$f"; fi
done | awk '{ print gsub("/","/") "\t" $0 }' | sort -rn | cut -f2- | while IFS= read -r f; do
  sign "$f"
done
# Every kind of nested bundle, not only frameworks and apps: FreeCAD carries a
# QuickLook plugin (.qlgenerator), and signing its app while that kept the
# vendor's seal made codesign fail on the app.
find "$APP/Contents" -type d \( -name '*.framework' -o -name '*.app' -o -name '*.qlgenerator' \
    -o -name '*.xpc' -o -name '*.appex' -o -name '*.plugin' -o -name '*.bundle' \) \
  | awk '{ print gsub("/","/") "\t" $0 }' | sort -rn | cut -f2- | while IFS= read -r b; do
  sign "$b"
done
sign "$APP"
codesign --verify --deep --strict "$APP" || die "the app's signature does not verify"

step "6/6  Check it runs, from a clean home, the way a stranger's Mac would"
SMOKE="$(mktemp -d /tmp/athena-smoke.XXXXXX)"
OUT="$(printf '{"cmd": "hello"}\n' \
  | env -i HOME="$SMOKE" PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 AI_CAD_PROVIDERS_FILE="$SMOKE/providers.json" \
      "$PY" "$RES/athena/gui_bridge.py" 2>"$SMOKE/stderr" || true)"
echo "$OUT" | grep -q '"kind": "ready"' || { cat "$SMOKE/stderr" >&2; die "the bundled pipeline did not say ready"; }
RUNDIR="$(env -i HOME="$SMOKE" PYTHONDONTWRITEBYTECODE=1 "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import paths; print(paths.support_dir() / 'run')" "$RES/athena")"
[[ -d "$RUNDIR" ]] || die "it did not make its run folder ($RUNDIR) in the support folder"
if (( KERNEL )); then
  KBIN="$(find "$RES/kernel" -path '*Contents/Resources/bin/freecadcmd' -o -path '*Contents/MacOS/FreeCADCmd' | head -1)"
  [[ -n "$KBIN" ]] || die "no freecadcmd inside the kernel"
  # As kernel_client starts it: FreeCAD's Python caches its bytecode beside the
  # settings, never inside FreeCAD.app.
  HOME="$SMOKE" PYTHONPYCACHEPREFIX="$SMOKE/pycache" "$KBIN" --version >/dev/null 2>&1 \
    || die "the bundled kernel does not start"
  # And the real thing: the bundled Python starts the bundled kernel the way the
  # app does and asks it for the (empty) design. This is what found the kernel's
  # log and bytecode being written into the app.
  env -i HOME="$SMOKE" PATH=/usr/bin:/bin PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
      "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import llm; r = llm.get_fusion_state(); assert r['status'] == 'success', r" \
      "$RES/athena" || die "the bundled Python could not run the bundled kernel"
fi
# Running any of it must not have touched the sealed bundle (a stray
# __pycache__ would break the signature). Checked last, after the kernel ran.
codesign --verify --deep --strict "$APP" || die "running it changed files inside the app: the signature no longer verifies"
rm -rf "$SMOKE"
echo "ok"

VERSION="$(sed -n 's|.*<key>CFBundleShortVersionString</key><string>\(.*\)</string>.*|\1|p' "$APP/Contents/Info.plist")"
[[ -n "$VERSION" ]] || die "no version in the app's Info.plist"
BUILD_NUMBER="$(sed -n 's|.*<key>CFBundleVersion</key><string>\(.*\)</string>.*|\1|p' "$APP/Contents/Info.plist")"
[[ "$BUILD_NUMBER" =~ ^[0-9]+$ ]] || die "the app's build number ($BUILD_NUMBER) is not a whole number: set BUILD_NUMBER in gui/version.conf"
if (( UPDATES )); then
  grep -q "<key>SUFeedURL</key><string>$SU_FEED_URL</string>" "$APP/Contents/Info.plist" \
    && grep -q "<key>SUPublicEDKey</key><string>$SU_PUBLIC_ED_KEY</string>" "$APP/Contents/Info.plist" \
    || die "gui/update.conf is filled in but the app was built without its update feed and key"
fi
echo
echo "Built $APP  (version $VERSION, $(du -sh "$APP" | cut -f1))"
if (( ! DMG )); then exit 0; fi

step "The disk image"
./make-dmg.sh --prebuilt
FINAL="$BUILD/Intuition-CAD-$VERSION.dmg"
mv "$BUILD/Intuition-CAD.dmg" "$FINAL"
if [[ "$SIGN_ID" != "-" ]]; then codesign --force --sign "$SIGN_ID" --timestamp "$FINAL"; fi
if [[ -n "$NOTARY_PROFILE" ]]; then
  step "Notarizing (Apple, a few minutes)"
  xcrun notarytool submit "$FINAL" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$FINAL"
  spctl --assess --type open --context context:primary-signature "$FINAL" \
    || die "Gatekeeper rejects the notarized image"
fi
( cd "$BUILD" && shasum -a 256 "Intuition-CAD-$VERSION.dmg" > "Intuition-CAD-$VERSION.dmg.sha256" )
echo
echo "Built $FINAL  ($(du -h "$FINAL" | cut -f1))"
cat "$BUILD/Intuition-CAD-$VERSION.dmg.sha256"

step "The upload folder"
# What goes on the release, under the names the website and the app look for.
# Computed on the FINAL image (after notarizing and stapling), because an update
# signature is over the exact bytes people download.
UPLOAD="$BUILD/upload"
rm -rf "$UPLOAD"
mkdir -p "$UPLOAD"
ln "$FINAL" "$UPLOAD/Intuition-CAD.dmg" 2>/dev/null || cp "$FINAL" "$UPLOAD/Intuition-CAD.dmg"
( cd "$UPLOAD" && shasum -a 256 Intuition-CAD.dmg > Intuition-CAD.dmg.sha256 )
if (( UPDATES )); then
  SIGN_UPDATE="${SPARKLE_SIGN_UPDATE:-$(command -v sign_update || true)}"
  [[ -n "$SIGN_UPDATE" && -x "$SIGN_UPDATE" ]] \
    || die "gui/update.conf is filled in, so the update must be signed: set SPARKLE_SIGN_UPDATE to Sparkle's bin/sign_update"
  SIG_OUT="$("$SIGN_UPDATE" "$UPLOAD/Intuition-CAD.dmg")" \
    || die "sign_update failed (is the update key in your Keychain? gui/RELEASE.md, \"Updates\")"
  "$PY" "$ROOT/tools/make_appcast.py" --version "$VERSION" --build "$BUILD_NUMBER" \
    --url "${UPDATE_DOWNLOAD_URL//\{version\}/$VERSION}" --sign-update-output "$SIG_OUT" \
    --notes "${RELEASE_NOTES:-}" --out "$UPLOAD/appcast.xml" \
    || die "could not write the appcast"
else
  echo "note: automatic updates are not configured (gui/update.conf), so there is no appcast."
fi
echo "Upload these to the release:"
ls -1 "$UPLOAD"
if [[ "$SIGN_ID" == "-" ]]; then
  echo "note: signed ad hoc. It will run here; another Mac's Gatekeeper will refuse it."
elif [[ -z "$NOTARY_PROFILE" ]]; then
  echo "note: signed but not notarized. Set NOTARY_PROFILE before publishing it."
fi
