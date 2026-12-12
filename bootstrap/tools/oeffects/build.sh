#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT [TARGET]}
target=${2:-$host}
set -- -o "$output"
if [[ $target != macos-arm64 || $target != "$host" ]]; then set -- "$@" --target "$target"; fi
exec "${OIL_SEED:-$root/seeds/oil-$host}" build \
    "$root/tools/oindex/"{scan,declarations,links,buffer}.oil \
    "$root/tools/olint/"{report,options,expressions,flow,builtins,effects,bindings,analysis}.oil \
    "$root/tools/ovis/surface.oil" "$root/tools/oeffects/"{shapes,infer,diff,main}.oil "$@"
