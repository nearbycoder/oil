#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 OUTPUT linux-x64|linux-arm64|macos-arm64" >&2
    exit 2
fi
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo "Need Linux x64/ARM64 or Apple silicon" >&2; exit 1 ;;
esac
dir=$(dirname -- "$0")
build=(build "$dir"/../../targets/macos/{sha256,image}.oil "$dir"/{map,image,snapshot,stack,json,main}.oil -o "$1")
case $2 in
    linux-x64|linux-arm64) build+=(--target "$2") ;;
    macos-arm64) ;;
    *) echo "Unsupported target: $2" >&2; exit 2 ;;
esac
if [[ -z ${OIL_SEED:-} && ( $host == macos-arm64 || $2 == macos-arm64 ) && $host != "$2" ]]; then
    echo "Set OIL_SEED to a cross-compiler for $2" >&2
    exit 2
fi
exec "${OIL_SEED:-$dir/../../seeds/oil-$host}" "${build[@]}"
