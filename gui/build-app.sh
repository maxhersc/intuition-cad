#!/bin/zsh
# Build Intuition CAD.app and open it.
#
#   gui/build-app.sh            build, install nothing, open the app
#   gui/build-app.sh --no-open  build only
#   gui/build-app.sh --release  build the bare app for gui/make-release.sh
#
# The app runs the pipeline from this checkout (gui_bridge.py one folder up)
# with the python3 found on your PATH right now; both are written into the
# bundle's Info.plist and can be changed later in Settings > General.
#
# --release writes neither (a release carries its own Python and pipeline,
# make-release.sh adds them), opens nothing, and leaves the app UNSIGNED:
# make-release.sh signs it once everything is inside.
set -euo pipefail
RELEASE=0
[[ "${1:-}" == "--release" ]] && RELEASE=1
# Resolve both before cd-ing: a relative $0 would resolve against the new cwd.
HERE="${0:A:h}"
ROOT="${HERE:h}"
cd "$HERE"
PYTHON="$(command -v python3)"
# Where the app is built. ATHENA_BUILD_DIR (an absolute path) moves it: a
# signed app cannot live in a folder that iCloud or Dropbox syncs (see
# gui/RELEASE.md), and a release has to be built outside one.
BUILD="${ATHENA_BUILD_DIR:-$HERE/build}"
mkdir -p "$BUILD"

# The version, and (for a release) where updates come from.
VERSION=0.0
BUILD_NUMBER=0
SU_FEED_URL=
SU_PUBLIC_ED_KEY=
UPDATE_DOWNLOAD_URL=
if [[ -f "$HERE/version.conf" ]]; then
  # shellcheck disable=SC1091
  source "$HERE/version.conf"
fi
if [[ -f "$HERE/update.conf" ]]; then
  # shellcheck disable=SC1091
  source "$HERE/update.conf"
fi

if (( ! RELEASE )) && ! "$PYTHON" -c "import openai, dotenv, rich" 2>/dev/null; then
  echo "warning: $PYTHON is missing the pipeline's packages." >&2
  echo "         run: $PYTHON -m pip install -r $ROOT/requirements.txt" >&2
fi

swift build -c release
APP="$BUILD/Intuition CAD.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp .build/release/AthenaApp "$APP/Contents/MacOS/Intuition CAD"
# Sparkle (automatic updates, UpdaterModel.swift) is a framework the executable
# loads at launch, so it has to be inside the app in every build, not only a
# release. SwiftPM puts it beside the product; the artifacts folder is the
# fallback. The executable is told to look in Contents/Frameworks.
SPARKLE_FW=""
for candidate in .build/release/Sparkle.framework \
    .build/artifacts/sparkle/Sparkle/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework; do
  if [[ -d "$candidate" ]]; then SPARKLE_FW="$candidate"; break; fi
done
if [[ -z "$SPARKLE_FW" ]]; then
  echo "error: Sparkle.framework was not found after swift build (looked in .build/release and .build/artifacts)." >&2
  exit 1
fi
mkdir -p "$APP/Contents/Frameworks"
ditto "$SPARKLE_FW" "$APP/Contents/Frameworks/Sparkle.framework"
install_name_tool -add_rpath "@executable_path/../Frameworks" "$APP/Contents/MacOS/Intuition CAD"
# Sparkle's licence (MIT) travels with it.
if [[ -f .build/checkouts/Sparkle/LICENSE ]]; then
  cp .build/checkouts/Sparkle/LICENSE "$APP/Contents/Resources/Sparkle-LICENSE.txt"
  # The checkout keeps it read-only; a read-only file in the bundle stops `xattr -cr` in
  # make-release.sh (and any later cleaning) with "Permission denied".
  chmod u+w "$APP/Contents/Resources/Sparkle-LICENSE.txt"
else
  echo "note: .build/checkouts/Sparkle/LICENSE not found - Sparkle's licence is not in this app." >&2
fi
cp Resources/Clouds.jpg "$APP/Contents/Resources/Clouds.jpg"
# The model switcher's company marks (Resources/Logos/README.md); a host with
# no file there gets a monogram.
if (( RELEASE )) && [[ "${SHIP_VENDOR_MARKS:-}" != "1" ]]; then
  # A release does not carry a vendor's mark until that vendor has approved it
  # (Resources/Logos/README.md: Anthropic's approval is not obtained). The
  # folder is there and empty, so every host shows its letter instead.
  mkdir -p "$APP/Contents/Resources/Logos"
else
  cp -R Resources/Logos "$APP/Contents/Resources/Logos"
fi
# The app icon is an Icon Composer bundle; actool compiles it into the asset
# catalog (Liquid Glass light/dark/tinted variants) plus a fallback .icns.
# actool ships with Xcode; with only the command line tools it is missing, so
# the icon is skipped and the app shows the generic one.
if xcrun --find actool >/dev/null 2>&1; then
  xcrun actool Resources/AppIcon.icon --compile "$APP/Contents/Resources" \
    --platform macosx --minimum-deployment-target 26.0 --app-icon AppIcon \
    --output-partial-info-plist "$BUILD/icon-partial.plist" >/dev/null
else
  echo "note: actool (Xcode) not found - building without the app icon." >&2
fi
if (( RELEASE )); then
  CHECKOUT_KEYS=""
else
  CHECKOUT_KEYS="  <key>AthenaProjectPath</key><string>$ROOT</string>
  <key>AthenaPython</key><string>$PYTHON</string>"
fi
# A release that has an update feed and a key looks for updates; anything else
# (a development build, a release with nothing set) does not, and Sparkle is
# never started.
UPDATE_KEYS=""
if (( RELEASE )) && [[ -n "$SU_FEED_URL" && -n "$SU_PUBLIC_ED_KEY" ]]; then
  UPDATE_KEYS="  <key>SUFeedURL</key><string>$SU_FEED_URL</string>
  <key>SUPublicEDKey</key><string>$SU_PUBLIC_ED_KEY</string>
  <key>SUEnableAutomaticChecks</key><true/>
  <key>SUScheduledCheckInterval</key><integer>86400</integer>"
fi
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Intuition CAD</string>
  <key>CFBundleDisplayName</key><string>Intuition CAD</string>
  <key>CFBundleIdentifier</key><string>com.athena.app</string>
  <key>CFBundleExecutable</key><string>Intuition CAD</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIconName</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$BUILD_NUMBER</string>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
$CHECKOUT_KEYS
$UPDATE_KEYS
</dict></plist>
PLIST
if (( RELEASE )); then
  echo "Built $APP  (release: unsigned, no checkout or Python written in)"
  exit 0
fi
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "Built $APP  (project: $ROOT, python: $PYTHON)"

if [[ "${1:-}" != "--no-open" ]]; then
  pkill -x "Intuition CAD" 2>/dev/null || true
  sleep 0.5
  open "$APP"
fi
