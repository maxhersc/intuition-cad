#!/bin/zsh
# Build Athena.app and open it.
#
#   gui/build-app.sh            build, install nothing, open the app
#   gui/build-app.sh --no-open  build only
#
# The app runs the pipeline from this checkout (gui_bridge.py one folder up)
# with the python3 found on your PATH right now; both are written into the
# bundle's Info.plist and can be changed later in Settings > General.
set -euo pipefail
# Resolve both paths before the cd: ${0:A} resolves a relative $0 against the
# CURRENT folder, so after the cd `gui/build-app.sh` would land one level deep.
HERE="${0:A:h}"
ROOT="${HERE:h}"
cd "$HERE"
PYTHON="$(command -v python3)"

if ! "$PYTHON" -c "import openai, dotenv, rich" 2>/dev/null; then
  echo "warning: $PYTHON is missing the pipeline's packages." >&2
  echo "         run: $PYTHON -m pip install -r $ROOT/requirements.txt" >&2
fi

swift build -c release
APP=build/Athena.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp .build/release/AthenaApp "$APP/Contents/MacOS/Athena"
cp Resources/Clouds.jpg "$APP/Contents/Resources/Clouds.jpg"
# The app icon is an Icon Composer bundle; actool compiles it into the asset
# catalog (Liquid Glass light/dark/tinted variants) plus a fallback .icns.
# actool ships with Xcode, not with the Command Line Tools, so a Mac with only
# the latter uses the copy compiled the last time someone had it. The icon is
# an enhancement: a missing actool must never cost the build.
if xcrun --find actool >/dev/null 2>&1; then
  xcrun actool Resources/AppIcon.icon --compile "$APP/Contents/Resources" \
    --platform macosx --minimum-deployment-target 26.0 --app-icon AppIcon \
    --output-partial-info-plist build/icon-partial.plist >/dev/null
  # Keep the fallback current with the icon it was compiled from.
  cp "$APP/Contents/Resources/Assets.car" "$APP/Contents/Resources/AppIcon.icns" Resources/Prebuilt/
else
  cp Resources/Prebuilt/Assets.car Resources/Prebuilt/AppIcon.icns "$APP/Contents/Resources/"
  echo "note: Xcode's actool is not installed, so the icon is the prebuilt copy in" >&2
  echo "      Resources/Prebuilt. A change to AppIcon.icon needs Xcode to show up." >&2
fi
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Athena</string>
  <key>CFBundleDisplayName</key><string>Athena</string>
  <key>CFBundleIdentifier</key><string>com.athena.app</string>
  <key>CFBundleExecutable</key><string>Athena</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIconName</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.2</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>AthenaProjectPath</key><string>$ROOT</string>
  <key>AthenaPython</key><string>$PYTHON</string>
</dict></plist>
PLIST
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "Built $PWD/$APP  (project: $ROOT, python: $PYTHON)"

if [[ "${1:-}" != "--no-open" ]]; then
  pkill -x Athena 2>/dev/null || true
  sleep 0.5
  open "$APP"
fi
