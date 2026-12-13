#!/usr/bin/env bash
# Stage the same verified files the install panel hashes and links to.
set -euo pipefail
destination=$(realpath "${1:?expected a fresh Pages staging directory}")
cd "$(dirname "$0")/../bootstrap"
sha256sum --check SHA256SUMS
case "$(uname -m)" in
    x86_64) host=x64 ;;
    aarch64) host=arm64 ;;
    *) echo "Build Windows downloads on Linux x64 or ARM64" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp seeds/oil-{linux-x64,linux-arm64,macos-arm64} "$destination/"
for target in linux-x64 linux-arm64; do
    tools/odriver/build.sh "$destination/odriver-$target" "$target"
done
tools/omac/build.sh "$destination/omac-macos-arm64"
cd targets/windows
sources=(source.oil expressions.oil statements.oil pe.oil x64.oil main.oil)
../../seeds/oil-linux-"$host" build "${sources[@]}" -o "$tmp/oil-pe"
"$tmp/oil-pe" build "${sources[@]}" -o "$destination/oil-windows-x64.exe"
cd "$destination"
sha256sum oil-linux-{x64,arm64} oil-macos-arm64 oil-windows-x64.exe odriver-linux-{x64,arm64} omac-macos-arm64 > SHA256SUMS
