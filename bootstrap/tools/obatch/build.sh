#!/usr/bin/env bash
# Build the private Oil worker for the driver or cross-target tests.
set -euo pipefail
unset CDPATH
root=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT [TARGET]}
target=${2:-$host}
set -- -o "$output"
if [[ $target != "$host" ]]; then set -- "$@" --target "$target"; fi

exec "$root/seeds/oil-$host" build "$root/tools/oindex/"{scan,declarations,links,query}.oil \
    "$root/lib/"{ascii,parse_u64}.oil "$root/targets/macos/sha256.oil" \
    "$root/tools/ofield/"{snapshot,select}.oil \
    "$root/tools/obatch/"{plan,bundle}.oil "$@"
