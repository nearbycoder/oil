#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT [TARGET]}
exec "${OIL_SEED:-$root/seeds/oil-$host}" build "$root/tools/oresource/model.oil" \
    "$root/tools/oindex/"{scan,declarations,links,buffer}.oil \
    "$root/tools/oresource/"{values,report,calls,walk,main}.oil -o "$output" --target "${2:-$host}"
