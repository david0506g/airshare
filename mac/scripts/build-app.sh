#!/bin/bash
# Build dist/纸飞机.app + dist/纸飞机-<version>.dmg.
#
# Requirements (build machine only):
#   - macOS 12+ with Xcode command line tools (swiftc, iconutil, hdiutil)
#   - Python 3.9+ with PyInstaller for rebuilding the backend
#
# The resulting app does NOT require Python on the target Mac.
set -euo pipefail
MAC_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO_ROOT="$(cd "$MAC_ROOT/.." && pwd)"
SHARED_ROOT="$REPO_ROOT/shared"
cd "$REPO_ROOT"
PYTHON_BIN="${PYTHON:-python3}"

VERSION="$(PYTHONPATH="$SHARED_ROOT" "$PYTHON_BIN" -c 'from airshare import __version__; print(__version__)')"
BUILD_TOKEN="$(date -u +%Y%m%d%H%M%S)"
APP_NAME="纸飞机"
APP="$REPO_ROOT/dist/$APP_NAME.app"
BUILD="$REPO_ROOT/build/macos"
BACKEND_DIST="$REPO_ROOT/dist/backend/AirShareBackend"

mkdir -p "$REPO_ROOT/dist"

if [[ "${1:-}" == "--rebuild-backend" || ! -x "$BACKEND_DIST/AirShareBackend" ]]; then
  echo "Building standalone Python backend…"
  if ! "$PYTHON_BIN" -c 'import PyInstaller' >/dev/null 2>&1; then
    echo "PyInstaller is required to build the backend." >&2
    echo "Install it with: $PYTHON_BIN -m pip install pyinstaller" >&2
    exit 1
  fi
  "$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onedir --name AirShareBackend \
    --paths "$SHARED_ROOT" \
    --hidden-import airshare.qrcodegen \
    --add-data "$SHARED_ROOT/airshare/web:airshare/web" \
    --distpath "$REPO_ROOT/dist/backend" \
    --workpath "$REPO_ROOT/build/backend-work" \
    --specpath "$REPO_ROOT/build" \
    "$MAC_ROOT/backend_entry.py"
fi

rm -rf "$APP" "$BUILD"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/backend" "$APP/Contents/Resources/licenses"

echo "Compiling native menu/window app…"
swiftc -swift-version 5 -parse-as-library -O -target arm64-apple-macos12.0 \
  -framework AppKit -framework WebKit -framework Foundation \
  "$MAC_ROOT/AirShareApp.swift" \
  "$MAC_ROOT/IncomingPanel.swift" \
  "$MAC_ROOT/StealthSwitch.swift" \
  -o "$APP/Contents/MacOS/AirShare"

cp "$MAC_ROOT/Info.plist" "$APP/Contents/Info.plist"
cp "$SHARED_ROOT/airshare/web/assets/donate.jpg" "$APP/Contents/Resources/donate.jpg"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $BUILD_TOKEN" "$APP/Contents/Info.plist"

echo "Bundling backend…"
cp -R "$BACKEND_DIST/AirShareBackend" "$APP/Contents/Resources/backend/"
cp -R "$BACKEND_DIST/_internal" "$APP/Contents/Resources/backend/"
printf '%s\n' "$BUILD_TOKEN" > "$APP/Contents/Resources/backend-build.txt"

cp "$REPO_ROOT/LICENSE" "$APP/Contents/Resources/LICENSE"
cp "$REPO_ROOT/THIRD_PARTY_NOTICES.md" "$APP/Contents/Resources/THIRD_PARTY_NOTICES.md"
cp "$REPO_ROOT/README.md" "$APP/Contents/Resources/README.md"
cp "$REPO_ROOT/licenses/Python-LICENSE.txt" "$APP/Contents/Resources/licenses/Python-LICENSE.txt"
cp "$REPO_ROOT/licenses/PyInstaller-COPYING.txt" "$APP/Contents/Resources/licenses/PyInstaller-COPYING.txt"

echo "Generating app icon…"
ICONSET="$BUILD/AppIcon.iconset"
mkdir -p "$ICONSET"
SOURCE_ICON="$MAC_ROOT/AppIcon-1024.png"
for spec in "16 icon_16x16" "32 icon_16x16@2x" "32 icon_32x32" "64 icon_32x32@2x" \
            "128 icon_128x128" "256 icon_128x128@2x" "256 icon_256x256" \
            "512 icon_256x256@2x" "512 icon_512x512" "1024 icon_512x512@2x"; do
  set -- $spec
  sips -z "$1" "$1" "$SOURCE_ICON" --out "$ICONSET/$2.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

xattr -cr "$APP" 2>/dev/null || true
chmod +x "$APP/Contents/MacOS/AirShare"
chmod +x "$APP/Contents/Resources/backend/AirShareBackend"

IDENTITY="${CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning 2>/dev/null | sed -n 's/.*"\(Developer ID Application:.*\)"/\1/p' | head -1)}"
if [ -n "$IDENTITY" ]; then
  echo "Signing bundled Python runtime with ${IDENTITY}…"
  while IFS= read -r -d '' executable; do
    if file -b "$executable" | grep -q "Mach-O"; then
      codesign --force --options runtime --timestamp --sign "$IDENTITY" "$executable" >/dev/null
    fi
  done < <(find "$APP/Contents/Resources/backend" -type f -print0)
  echo "Signing app with ${IDENTITY}…"
  if ! codesign --force --options runtime --timestamp --sign "$IDENTITY" "$APP"; then
    echo "Timestamp signing failed; signing without a timestamp…" >&2
    codesign --force --options runtime --sign "$IDENTITY" "$APP"
  fi
else
  echo "Signing (ad-hoc)…"
  codesign --force --deep --sign - --timestamp=none "$APP" >/dev/null
fi
codesign --verify --deep --strict "$APP"

if [ -n "${NOTARY_PROFILE:-}" ]; then
  echo "Notarizing app with profile ${NOTARY_PROFILE}…"
  NOTARY_ZIP="$BUILD/纸飞机-notarize.zip"
  rm -f "$NOTARY_ZIP"
  ditto -c -k --keepParent "$APP" "$NOTARY_ZIP"
  xcrun notarytool submit "$NOTARY_ZIP" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$APP"
  xcrun stapler validate "$APP"
  spctl -a -vvv -t exec "$APP"
fi

echo "Building DMG…"
STAGE="$BUILD/dmg"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
hdiutil create -quiet -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO \
  "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
if [ -n "$IDENTITY" ]; then
  codesign --force --timestamp --sign "$IDENTITY" "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
fi

if [ -n "${NOTARY_PROFILE:-}" ]; then
  echo "Notarizing DMG with profile ${NOTARY_PROFILE}…"
  xcrun notarytool submit "$REPO_ROOT/dist/纸飞机-$VERSION.dmg" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
  xcrun stapler validate "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
  spctl -a -vvv -t open --context context:primary-signature "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
fi

echo
echo "Built:"
echo "  $APP"
echo "  $REPO_ROOT/dist/纸飞机-$VERSION.dmg"
du -sh "$APP" "$REPO_ROOT/dist/纸飞机-$VERSION.dmg"
