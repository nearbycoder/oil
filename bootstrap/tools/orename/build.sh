#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
root=$(cd -- "$(dirname -- "$0")/../.." && pwd -P)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT_DIRECTORY [TARGET]}
target=${2:-$host}
set --
if [[ $target != "$host" ]]; then set -- --target "$target"; fi
seed="$root/seeds/oil-$host"
"$seed" build "$root"/tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
    "$root/tools/olint/builtins.oil" "$root/tools/oindex/rename.oil" \
    "$root"/tools/orename/{plan,render}.oil -o "$output/planner" "$@"
"$seed" build "$root"/lib/json/{strings,parse,navigation,values}.oil \
    "$root/tools/orename/audit.oil" -o "$output/audit" "$@"
