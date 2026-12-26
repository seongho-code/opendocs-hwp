#!/bin/bash
# Builds "OpenDocs HWP.app" (the editor as a Mac application) into dist/, with the Command Line Tools only (no Xcode project).
#   macos/build.sh             build dist/OpenDocs HWP.app
#   macos/build.sh --install   build, then copy it to ~/Applications (replacing an older copy)
#   macos/build.sh --release   the app people download: with a Python of its own inside, and dist/OpenDocs-HWP-Mac.zip
# The app carries this checkout's src/opendocs_hwp (Resources/python). Without --release it runs it with a Python 3.10+
# found on the computer; with it, with the one in Resources/runtime (python-build-standalone, for both kinds of Mac).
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

MODE="${1:-}"

# The Python put into a release: github.com/astral-sh/python-build-standalone, checked against these SHA-256 sums.
PY_VERSION=3.14.11
PY_BUILD=20261215
PY_SHA256_arm64=31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c
PY_SHA256_x86_64=9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191

unpack_python() {  # arm64|x86_64: $WORK/py-ARCH/{python3,python3.14/}, without what the editor never uses
  local arch="$1" cpu="${1/arm64/aarch64}" sum="PY_SHA256_$1" cache="$ROOT/build/downloads" xy="${PY_VERSION%.*}"
  local file="cpython-$PY_VERSION+$PY_BUILD-$cpu-apple-darwin-install_only_stripped.tar.gz" to="$WORK/py-$arch"
  mkdir -p "$cache" "$WORK/$arch" "$to"
  if [[ ! -f "$cache/$file" ]]; then
    curl -fsSL -o "$cache/$file.part" "https://github.com/astral-sh/python-build-standalone/releases/download/$PY_BUILD/${file/+/%2B}"
    mv "$cache/$file.part" "$cache/$file"
  fi
  echo "${!sum}  $cache/$file" | shasum -a 256 -c - >/dev/null || { echo "$file: wrong SHA-256" >&2; exit 1; }
  tar xzf "$cache/$file" -C "$WORK/$arch"
  local lib="$WORK/$arch/python/lib/python$xy"
  rm -rf "$lib"/{site-packages,test,idlelib,tkinter,turtledemo,turtle.py,ensurepip,venv,pydoc_data,config-*} "$lib"/lib-dynload/{_tkinter,_test,_ctypes_test,xxlimited}*
  find "$lib" -name __pycache__ -type d -prune -exec rm -rf {} +
  mv "$lib" "$to/python$xy"
  mv "$WORK/$arch/python/bin/python$xy" "$to/python3"
}

# Resources/runtime/{bin/python3,lib/python3.14}: one Python whose programs run on both kinds of Mac. (Two Pythons side by
# side would do too, but then the app holds programs for Intel only, and macOS 27 warns that it will not run on macOS 28.)
add_runtime() {
  local xy="${PY_VERSION%.*}" to="$APP/Contents/Resources/runtime" f
  unpack_python arm64
  unpack_python x86_64
  mkdir -p "$to/bin" "$to/lib"
  lipo -create "$WORK/py-arm64/python3" "$WORK/py-x86_64/python3" -output "$to/bin/python3"
  cp -R "$WORK/py-arm64/python$xy" "$to/lib/"
  (cd "$WORK/py-arm64/python$xy" && find . -name '*.so') | while read -r f; do
    lipo -create "$WORK/py-arm64/python$xy/$f" "$WORK/py-x86_64/python$xy/$f" -output "$to/lib/python$xy/$f"
  done
  find "$to" \( -name '*.so' -o -name python3 \) -type f -exec codesign --force --sign - {} + 2>/dev/null  # (both halves)
}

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
if [[ "$MODE" == "--release" ]]; then add_runtime; fi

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

if [[ "$MODE" == "--release" ]]; then
  codesign --verify --strict "$APP"
  rm -f "$DIST/OpenDocs-HWP-Mac.zip"
  ditto -c -k --keepParent "$APP" "$DIST/OpenDocs-HWP-Mac.zip"
  echo "built: $DIST/OpenDocs-HWP-Mac.zip"
fi

if [[ "$MODE" == "--install" ]]; then
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/$NAME.app"
  cp -R "$APP" "$HOME/Applications/"
  /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$HOME/Applications/$NAME.app" 2>/dev/null || true
  echo "installed: $HOME/Applications/$NAME.app"
fi
