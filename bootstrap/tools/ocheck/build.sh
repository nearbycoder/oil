#!/usr/bin/env bash
# Build a standalone Linux checker from the local seed and trusted source.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo 'usage: build.sh OUTPUT [linux-x64|linux-arm64]' >&2
    exit 2
fi
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 2 ;;
esac
output=$1
target=${2:-$host}
here=$(cd "$(dirname "$0")" && pwd)
seed=${OIL_SEED:-"$here/../../seeds/oil-$host"}
runner=()
if [[ -n ${OIL_RUNNER:-} ]]; then runner=("$OIL_RUNNER"); fi
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
"${runner[@]}" "$seed" build "$here/prepare.oil" -o "$tmp/prepare"
"${runner[@]}" "$tmp/prepare" <"$here/../../oil.oil" >"$tmp/shared.oil"
"${runner[@]}" "$seed" build "$tmp/shared.oil" "$here/single.oil" "$here/oneshot.oil" "$here/builder.oil" -o "$tmp/builder"
# Only the stream checker can count instruction templates without emitting them.
"${runner[@]}" "$tmp/prepare" 'fn code(' <"$tmp/shared.oil" >"$tmp/stream.oil"
cat "$here/reuse.oil" "$tmp/stream.oil" "$here/single.oil" "$here/checker.oil" |
    "${runner[@]}" "$tmp/builder" "$target" "$output"
