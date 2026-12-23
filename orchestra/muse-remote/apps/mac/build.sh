#!/bin/bash
# Builds "Muse 리모컨.app" with the Command Line Tools: ./build.sh http://hub:8091/ [http://pc:8090/ ...]
# The result is in build/. It is signed for local use only, not for the App Store.
set -euo pipefail
cd "$(dirname "$0")"
[ $# -ge 1 ] || { echo "usage: $0 URL..." >&2; exit 1; }
app="build/Muse 리모컨.app"
rm -rf "$app" build/icon.iconset
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/icon.iconset
for size in 16 32 128 256; do
  sips -z $size $size ../../icon.png --out build/icon.iconset/icon_${size}x${size}.png >/dev/null
  sips -z $((size * 2)) $((size * 2)) ../../icon.png --out build/icon.iconset/icon_${size}x${size}@2x.png >/dev/null
done
iconutil -c icns build/icon.iconset -o "$app/Contents/Resources/icon.icns"
swiftc -O -target arm64-apple-macos13 main.swift -o "$app/Contents/MacOS/MuseRemote"
cp Info.plist "$app/Contents/Info.plist"
for url in "$@"; do /usr/libexec/PlistBuddy -c "Add :MuseURLs: string $url" "$app/Contents/Info.plist"; done
codesign --force --sign - "$app"
echo "$PWD/$app"
