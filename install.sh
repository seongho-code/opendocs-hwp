#!/bin/bash
# Installs the Mac app of the latest release for this user (~/Applications), or updates it:
#   curl -fsSL https://raw.githubusercontent.com/seongho-code/opendocs-hwp/main/install.sh | bash
# It downloads OpenDocs-HWP-Mac.zip, checks it against the release's SHA256SUMS.txt and unpacks it; nothing else changes.
set -euo pipefail

NAME="OpenDocs HWP"
FROM="${OPENDOCS_HWP_DOWNLOAD:-https://github.com/seongho-code/opendocs-hwp/releases/latest/download}"
TO="${OPENDOCS_HWP_APPS:-$HOME/Applications}"

main() {  # (a function, so that a download cut short runs nothing)
  if [[ "$(uname -s)" != Darwin ]]; then
    echo "이 스크립트는 맥용입니다. Windows와 리눅스는 https://github.com/seongho-code/opendocs-hwp#설치 를 보세요." >&2
    exit 1
  fi
  if [[ "$(sw_vers -productVersion | cut -d. -f1)" -lt 12 ]]; then
    echo "macOS 12 이상이 필요합니다." >&2
    exit 1
  fi
  if [[ -d "${TO}/${NAME}.app" ]] && pgrep -f "${TO}/${NAME}.app/Contents/MacOS/" >/dev/null; then
    echo "${NAME}이(가) 실행 중입니다. 앱을 끝낸 뒤 다시 실행해 주세요." >&2
    exit 1
  fi
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  echo "내려받는 중..."
  curl -fL --progress-bar -o "$WORK/OpenDocs-HWP-Mac.zip" "$FROM/OpenDocs-HWP-Mac.zip"
  curl -fsSL -o "$WORK/SHA256SUMS.txt" "$FROM/SHA256SUMS.txt"
  (cd "$WORK" && grep ' OpenDocs-HWP-Mac.zip$' SHA256SUMS.txt | shasum -a 256 -c - >/dev/null) || {
    echo "내려받은 파일이 릴리스의 SHA-256과 다릅니다. 다시 시도해 주세요." >&2
    exit 1
  }
  ditto -x -k "$WORK/OpenDocs-HWP-Mac.zip" "$WORK/app"
  mkdir -p "$TO"
  rm -rf "${TO:?}/${NAME}.app"
  mv "$WORK/app/${NAME}.app" "${TO}/"
  /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "${TO}/${NAME}.app" 2>/dev/null || true
  echo "설치했습니다: ${TO}/${NAME}.app"
  echo "Launchpad나 Spotlight에서 '${NAME}'를 찾아 여세요. 지우려면 이 앱을 휴지통에 넣으면 됩니다."
}

main "$@"
