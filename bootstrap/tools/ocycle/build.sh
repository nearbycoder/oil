#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT [TARGET]}
exec "${OIL_SEED:-$root/seeds/oil-$host}" build --strict-borrows \
    "$root/tools/oindex/"{scan,declarations,links,query,buffer}.oil \
    "$root/targets/macos/sha256.oil" "$root/tools/osession/snapshot.oil" \
    "$root/lib/json/"{strings,parse,navigation,quote}.oil \
    "$root/tools/ocycle/"{sources,trace,context,main}.oil \
    -o "$output" --target "${2:-$host}"
