#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || -z $1 ]]; then
    echo "Usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
target=${2:-$host}
case $target in
    linux-x64|linux-arm64) ;;
    *) echo 'Expected linux-x64 or linux-arm64' >&2; exit 2 ;;
esac
dir=$(dirname -- "$0")
exec "$dir/../../seeds/oil-$host" build "$dir"/../../targets/macos/sha256.oil \
    "$dir"/../ofmt/{lex,groups}.oil "$dir"/{map,main}.oil -o "$1" --target "$target"
