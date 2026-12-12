#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 || -z $1 ]]; then
    echo "Usage: $0 OUTPUT linux-x64|linux-arm64|macos-arm64" >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo "Need Linux x64/ARM64 or Apple silicon" >&2; exit 1 ;;
esac
dir=$(dirname "$0")
build=(build "$dir/../../lib/ascii.oil" "$dir/../../targets/macos/sha256.oil"
       "$dir"/{manifest,order,imports,main}.oil -o "$1")
case "${host%%-*}:$2" in
    linux:linux-x64|linux:linux-arm64) build+=(--target "$2") ;;
    macos:macos-arm64) ;; # The Mac seed only accepts native builds.
    *) echo "Unsupported opack target $2 on $host" >&2; exit 2 ;;
esac
exec "$dir/../../seeds/oil-$host" "${build[@]}"
