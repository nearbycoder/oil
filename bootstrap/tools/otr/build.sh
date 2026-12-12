#!/usr/bin/env bash
set -euo pipefail
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    *) echo "otr needs a Linux x64 or ARM64 build host" >&2; exit 1 ;;
esac
if (( $# < 1 || $# > 2 )); then
    echo "usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 1
fi
dir=$(cd -- "$(dirname -- "$0")" && pwd)
exec "$dir/../../seeds/oil-$host" build "$dir/../../lib/streams/bulk.oil" "$dir/sets.oil" "$dir/delete.oil" "$dir/main.oil" -o "$1" --target "${2:-$host}"
