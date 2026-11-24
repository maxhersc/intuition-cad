#!/bin/zsh
# Build Intuition-CAD.dmg: the app and an Applications shortcut in a window over the
# sky, with an arrow saying which way to drag.
#
#   gui/make-dmg.sh              -> gui/build/Intuition-CAD.dmg (builds the app first)
#   gui/make-dmg.sh --prebuilt   -> the same, from the build/Intuition CAD.app that is
#                                   already there (gui/make-release.sh's)
#
# Both build in gui/build, or in $ATHENA_BUILD_DIR when that is set.
#
# Arranging the window (background, icon size, icon positions) is done by
# Finder itself over AppleScript — the only tool on a stock Mac that writes a
# disk image's window layout — so the first run asks for permission to
# control Finder.
set -euo pipefail
cd "${0:A:h}"

VOLUME="Intuition CAD"
BUILD="${ATHENA_BUILD_DIR:-$PWD/build}"   # see build-app.sh
STAGE="$BUILD/dmg-stage"
RW="$BUILD/Intuition-CAD-rw.dmg"
OUT="$BUILD/Intuition-CAD.dmg"
APP="$BUILD/Intuition CAD.app"

if [[ "${1:-}" != "--prebuilt" ]]; then
  ./build-app.sh --no-open
fi

# Anything still mounted from a previous attempt would make this volume
# "Intuition CAD 1" and every path below wrong.
if [[ -d "/Volumes/$VOLUME" ]]; then hdiutil detach "/Volumes/$VOLUME" -quiet || true; fi

rm -rf "$STAGE" "$RW" "$OUT"
mkdir -p "$STAGE/.background"
# -c clones on APFS (no second copy of a 3 GB release app on disk) and falls back
# to an ordinary copy anywhere else.
cp -cR "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
swift Installer/background.swift Resources/Clouds.jpg "$STAGE/.background"
tiffutil -cathidpicheck "$STAGE/.background/background.png" "$STAGE/.background/background@2x.png" \
  -out "$STAGE/.background/background.tiff" 2>/dev/null
rm "$STAGE/.background/background.png" "$STAGE/.background/background@2x.png"
cp "$APP/Contents/Resources/AppIcon.icns" "$STAGE/.VolumeIcon.icns"

hdiutil create -volname "$VOLUME" -srcfolder "$STAGE" -ov -format UDRW -fs HFS+ "$RW" -quiet
DEVICE=$(hdiutil attach -readwrite -noverify -noautoopen "$RW" | grep -E '^/dev/' | head -1 | awk '{print $1}')
MOUNT="/Volumes/$VOLUME"
SetFile -a C "$MOUNT"                 # use .VolumeIcon.icns as the disk's icon
SetFile -a V "$MOUNT/.background" "$MOUNT/.VolumeIcon.icns"

# Window: 660 x 420 content, matching Installer/background.swift, with the
# app and Applications on the two pools of light the background draws.
osascript <<APPLESCRIPT
tell application "Finder"
  tell disk "$VOLUME"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set the bounds of container window to {200, 140, 860, 588}
    set viewOptions to the icon view options of container window
    set arrangement of viewOptions to not arranged
    set icon size of viewOptions to 112
    set text size of viewOptions to 13
    set background picture of viewOptions to (POSIX file "$MOUNT/.background/background.tiff") as alias
    set position of item "Intuition CAD.app" of container window to {170, 250}
    set position of item "Applications" of container window to {490, 250}
    close
    open
    update without registering applications
    delay 1.5
    close
  end tell
end tell
APPLESCRIPT

sync
hdiutil detach "$DEVICE" -quiet
hdiutil convert "$RW" -format UDZO -imagekey zlib-level=9 -o "$OUT" -quiet
rm -f "$RW"
echo "Built $OUT"
