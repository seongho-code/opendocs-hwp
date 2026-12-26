#!/bin/bash
# Builds everything a GitHub release carries into dist/ (on a Mac: the app needs swiftc). Publish with:
#   gh release create vX.Y.Z dist/OpenDocs-HWP-* dist/opendocs_hwp-* dist/SHA256SUMS.txt
# The Windows installer is made in a container when Docker runs (Debian's NSIS makes a 64-bit one), else with makensis.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
grep -q "__version__ = \"$VERSION\"" src/opendocs_hwp/__init__.py || { echo "__init__.py has another version than pyproject.toml ($VERSION)" >&2; exit 1; }
mkdir -p dist
rm -f dist/OpenDocs-HWP-* dist/opendocs_hwp-* dist/SHA256SUMS.txt

macos/build.sh --release
if docker info >/dev/null 2>&1; then
  docker run --rm --platform linux/amd64 -v "$PWD:/repo" -w /repo debian:trixie-slim bash -c \
    'apt-get -qq update && apt-get -qq install -y --no-install-recommends nsis python3 ca-certificates >/dev/null 2>&1 && python3 packaging/windows/build.py --x64'
else
  python3 packaging/windows/build.py
fi
if command -v uv >/dev/null; then uv build -q --out-dir dist; else python3 -m build --outdir dist; fi
rm -f dist/.gitignore

(cd dist && shasum -a 256 OpenDocs-HWP-* opendocs_hwp-* > SHA256SUMS.txt && cat SHA256SUMS.txt)
