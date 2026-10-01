#!/bin/zsh
# Build Athena.dmg: the app and an Applications shortcut in a window over the
# sky, with an arrow saying which way to drag.
#
#   gui/make-dmg.sh        -> gui/build/Athena.dmg
#
# Arranging the window (background, icon size, icon positions) is done by
# Finder itself over AppleScript — the only tool on a stock Mac that writes a
# disk image's window layout — so the first run asks for permission to
# control Finder.
set -euo pipefail
cd "${0:A:h}"

VOLUME="Athena"
STAGE=build/dmg-stage
RW=build/Athena-rw.dmg
OUT=build/Athena.dmg

./build-app.sh --no-open

# Anything still mounted from a previous attempt would make this volume
# "Athena 1" and every path below wrong.
if [[ -d "/Volumes/$VOLUME" ]]; then hdiutil detach "/Volumes/$VOLUME" -quiet || true; fi

rm -rf "$STAGE" "$RW" "$OUT"
mkdir -p "$STAGE/.background"
cp -R build/Athena.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
swift Installer/background.swift Resources/Clouds.jpg "$STAGE/.background"
tiffutil -cathidpicheck "$STAGE/.background/background.png" "$STAGE/.background/background@2x.png" \
  -out "$STAGE/.background/background.tiff" 2>/dev/null
rm "$STAGE/.background/background.png" "$STAGE/.background/background@2x.png"
cp build/Athena.app/Contents/Resources/AppIcon.icns "$STAGE/.VolumeIcon.icns"

hdiutil create -volname "$VOLUME" -srcfolder "$STAGE" -ov -format UDRW -fs HFS+ "$RW" -quiet
DEVICE=$(hdiutil attach -readwrite -noverify -noautoopen "$RW" | grep -E '^/dev/' | head -1 | awk '{print $1}')
MOUNT="/Volumes/$VOLUME"
# A failure below must not leave the working image mounted: the next run
# would then mount as "Athena 1" and put every path wrong.
trap '[[ -d "$MOUNT" ]] && hdiutil detach "$MOUNT" -quiet 2>/dev/null; rm -f "$RW"' EXIT
SetFile -a C "$MOUNT"                 # use .VolumeIcon.icns as the disk's icon
SetFile -a V "$MOUNT/.background" "$MOUNT/.VolumeIcon.icns"

# Window: 660 x 420 content, matching Installer/background.swift, with the
# app and Applications on the two pools of light the background draws.
osascript <<APPLESCRIPT
tell application "Finder"
  -- Finder learns of a new volume a moment after it mounts; asking for the
  -- disk before then fails with "Can't get disk".
  repeat 40 times
    if exists disk "$VOLUME" then exit repeat
    delay 0.25
  end repeat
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
    set position of item "Athena.app" of container window to {170, 250}
    set position of item "Applications" of container window to {490, 250}
    close
    open
    update without registering applications
    delay 1.5
    close
  end tell
end tell
APPLESCRIPT

# Finder's pass above can take the volume icon away again (seen on macOS 27:
# the file was in the image before it and gone after), so it is put back and
# flagged once Finder is done.
if [[ ! -f "$MOUNT/.VolumeIcon.icns" ]]; then
  cp build/Athena.app/Contents/Resources/AppIcon.icns "$MOUNT/.VolumeIcon.icns"
fi
SetFile -a C "$MOUNT"
SetFile -a V "$MOUNT/.VolumeIcon.icns"

sync
hdiutil detach "$DEVICE" -quiet
hdiutil convert "$RW" -format UDZO -imagekey zlib-level=9 -o "$OUT" -quiet
rm -f "$RW"
echo "Built $PWD/$OUT"
