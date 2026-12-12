#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
exec "$root/seeds/oil-$host" build "$root/lib/ascii.oil" "$root/tools/ouniq/"{options,main}.oil \
    -o "${1:?usage: build.sh OUTPUT [TARGET]}" --target "${2:-$host}"
