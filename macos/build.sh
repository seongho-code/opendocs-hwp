#!/bin/bash
# Builds "OpenDocs HWP.app" (the editor as a Mac application) into dist/, with the Command Line Tools only (no Xcode project).
#   macos/build.sh             build dist/OpenDocs HWP.app
#   macos/build.sh --install   build, then copy it to ~/Applications (replacing an older copy)
# The app carries this checkout's src/opendocs_hwp (Resources/python) and runs it with a Python 3.10+ found on the computer.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="OpenDocs HWP"
BUNDLE_ID="local.opendocs-hwp.editor"
DIST="${ODH_APP_DIST:-$ROOT/dist}"  # (tests build elsewhere)
APP="$DIST/$NAME.app"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/odh-app.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml" | head -1)"
MIN_MACOS=12.0

command -v swiftc >/dev/null || { echo "swiftc not found: install the Command Line Tools (xcode-select --install)" >&2; exit 1; }

echo "building $NAME $VERSION"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/python"

# the program (arm64 and x86_64 when both SDK slices build; else the machine's own)
ARCH="$(uname -m)"
TARGETS=("arm64-apple-macos$MIN_MACOS" "x86_64-apple-macos$MIN_MACOS")
BINS=()
for t in "${TARGETS[@]}"; do
  out="$WORK/app-${t%%-*}"
  if swiftc -O -swift-version 5 -target "$t" -o "$out" "$ROOT/macos/OpenDocsHWP.swift" -framework Cocoa -framework WebKit 2>"$WORK/swiftc-${t%%-*}.log"; then
    BINS+=("$out")
  elif [[ "$t" == "$ARCH"* ]]; then
    cat "$WORK/swiftc-${t%%-*}.log" >&2; exit 1
  fi
done
lipo -create "${BINS[@]}" -output "$APP/Contents/MacOS/$NAME"

# the icon
swiftc -O -swift-version 5 -o "$WORK/make_icon" "$ROOT/macos/make_icon.swift" -framework Cocoa
"$WORK/make_icon" "$WORK/AppIcon.iconset"
iconutil -c icns -o "$APP/Contents/Resources/AppIcon.icns" "$WORK/AppIcon.iconset"

# the editor (Python package, no caches), the licence and notices
rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/src/opendocs_hwp" "$APP/Contents/Resources/python/"
cp "$ROOT/LICENSE" "$ROOT/NOTICE" "$APP/Contents/Resources/"

# .hwp/.hwpx: the type identifiers the Hancom viewer declares, and our own for computers without it. Rank Alternate:
# the app is listed under 다음으로 열기 and can be made the default (정보 가져오기 > 다음으로 열기 > 모두 변경).
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key><string>$NAME</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleDevelopmentRegion</key><string>ko</string>
  <key>LSMinimumSystemVersion</key><string>$MIN_MACOS</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSSupportsAutomaticTermination</key><false/>
  <key>NSHumanReadableCopyright</key><string>Apache License 2.0. 본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.</string>
  <key>NSAppTransportSecurity</key>
  <dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>CFBundleDocumentTypes</key>
  <array>
    <dict>
      <key>CFBundleTypeName</key><string>한글 문서 (HWP)</string>
      <key>CFBundleTypeRole</key><string>Editor</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key>
      <array><string>com.haansoft.HancomOfficeViewer.mac.hwp</string><string>$BUNDLE_ID.hwp</string></array>
    </dict>
    <dict>
      <key>CFBundleTypeName</key><string>한글 문서 (HWPX)</string>
      <key>CFBundleTypeRole</key><string>Editor</string>
      <key>LSHandlerRank</key><string>Alternate</string>
      <key>LSItemContentTypes</key>
      <array><string>com.haansoft.HancomOfficeViewer.mac.hwpx</string><string>$BUNDLE_ID.hwpx</string></array>
    </dict>
  </array>
  <key>UTImportedTypeDeclarations</key>
  <array>
    <dict>
      <key>UTTypeIdentifier</key><string>$BUNDLE_ID.hwp</string>
      <key>UTTypeDescription</key><string>한글 문서 (HWP)</string>
      <key>UTTypeConformsTo</key><array><string>public.data</string><string>public.composite-content</string></array>
      <key>UTTypeTagSpecification</key><dict><key>public.filename-extension</key><array><string>hwp</string></array></dict>
    </dict>
    <dict>
      <key>UTTypeIdentifier</key><string>$BUNDLE_ID.hwpx</string>
      <key>UTTypeDescription</key><string>한글 문서 (HWPX)</string>
      <key>UTTypeConformsTo</key><array><string>public.data</string><string>public.composite-content</string></array>
      <key>UTTypeTagSpecification</key><dict><key>public.filename-extension</key><array><string>hwpx</string></array></dict>
    </dict>
  </array>
</dict>
</plist>
EOF
plutil -lint "$APP/Contents/Info.plist" >/dev/null

# an ad-hoc signature (the app runs on this computer; another computer's Gatekeeper asks before the first run)
codesign --force --deep --sign - "$APP" 2>/dev/null
echo "built: $APP"

if [[ "${1:-}" == "--install" ]]; then
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/$NAME.app"
  cp -R "$APP" "$HOME/Applications/"
  /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$HOME/Applications/$NAME.app" 2>/dev/null || true
  echo "installed: $HOME/Applications/$NAME.app"
fi
