#!/usr/bin/env bash
set -euo pipefail
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
if (( $# < 1 || $# > 2 )); then
    echo "Usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
dir=$(dirname -- "$0")
lib="$dir/../../lib"
index="$dir/../oindex"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

# Build the adapter for the seed CPU, even when the server targets the
# other CPU. Use the same emulator for the seed and its generated helper.
runner=()
if [[ -n ${OIL_EMULATOR:-} ]]; then runner=("$OIL_EMULATOR"); fi
compiler=( "${runner[@]}" "${OIL_SEED:-$dir/../../seeds/oil-$host}" )
"${compiler[@]}" build "$dir/prepare.oil" -o "$tmp/prepare"
"${runner[@]}" "$tmp/prepare" "$index"/{scan,declarations,query,buffer}.oil \
    "$tmp"/{parser,cursor,buffer}.oil

"${compiler[@]}" build "$dir"/{layout,check-limits}.oil "$lib/ascii.oil" "$lib"/streams/{page,input,records}.oil \
    "$lib"/json/{strings,parse,navigation,quote}.oil "$lib/utf8/codec.oil" \
    "$tmp/parser.oil" "$index/links.oil" "$tmp"/{cursor,buffer}.oil \
    "$dir"/{transport,documents,navigation,cycles,diagnostics,main}.oil -o "$1" --target "${2:-$host}"
