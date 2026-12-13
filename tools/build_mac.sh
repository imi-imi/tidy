#!/bin/bash
# Builds tidy.app and wraps it in tidy.dmg (run on a Mac: bash tools/build_mac.sh).
# The app is not signed with an Apple developer account, so the first time it opens on a Mac
# people need System Settings > Privacy & Security > "Open Anyway" (see the README).
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="$(tr -d ' \r\n' < VERSION)"
PY="${PYTHON:-python3}"

echo "== Installing the app builder (PyInstaller) and the drag-and-drop helper"
"$PY" -m pip install --upgrade --quiet pyinstaller pillow certifi tkinterdnd2

echo "== Making the app icon"
"$PY" - <<'PY'
from PIL import Image
Image.open("assets/logo_dark.png").convert("RGBA").save(
    "build_icon.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512)])
PY

# universal2 = one app that runs on both Apple Silicon (M1 and newer) and older Intel Macs,
# when this Python supports it. Otherwise it's built for this Mac's own chip.
ARCH="$("$PY" -c 'import sysconfig; print("universal2" if "universal2" in sysconfig.get_platform() else "")')"
ARCH_FLAG=()
if [ -n "$ARCH" ]; then ARCH_FLAG=(--target-arch universal2); fi

echo "== Building tidy.app ${ARCH:-(this Mac's chip only)}"
rm -rf build dist
"$PY" -m PyInstaller --windowed --clean --noconfirm --name tidy --icon build_icon.icns \
    --osx-bundle-identifier io.github.imi-imi.tidy "${ARCH_FLAG[@]}" \
    --collect-all tkinterdnd2 --hidden-import certifi tidy.py

# version number and dark-mode support in the app's Info.plist
PLIST=dist/tidy.app/Contents/Info.plist
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :NSHumanReadableCopyright string Free and open source. github.com/imi-imi/tidy" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 11.0" "$PLIST" 2>/dev/null || true
# PyInstaller gives the app an "ad-hoc" signature (no Apple account needed); redo it after editing Info.plist
codesign --force --deep --sign - dist/tidy.app

echo "== Making tidy.dmg"
STAGE="$(mktemp -d)"
cp -R dist/tidy.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"   # so people can drag tidy into Applications
rm -f dist/tidy.dmg
hdiutil create -volname "tidy $VERSION" -srcfolder "$STAGE" -ov -format UDZO dist/tidy.dmg
rm -rf "$STAGE" build_icon.icns

echo "Done: dist/tidy.dmg"
