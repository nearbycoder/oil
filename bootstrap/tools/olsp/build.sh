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

# The CLI terminates on invalid source. Adapt only temporary inputs, as in
# ovis. The resolver and cursor query operate on successful parses only.
awk -f "$dir/index.awk" "$index"/{scan,declarations}.oil > "$tmp/parser.oil"
awk '/^fn / { use = $2 ~ /^(under_cursor|locate)\(/ } use' "$index/query.oil" > "$tmp/cursor.oil"
awk '/^fn / { use = $2 !~ /^send\(/ } use' "$index/buffer.oil" > "$tmp/buffer.oil"

compiler=( "${OIL_SEED:-$dir/../../seeds/oil-$host}" )
if [[ -n ${OIL_EMULATOR:-} ]]; then compiler=( "$OIL_EMULATOR" "${compiler[@]}" ); fi
"${compiler[@]}" build "$dir/layout.oil" "$lib/ascii.oil" "$lib"/streams/{page,input,records}.oil \
    "$lib"/json/{strings,parse,navigation,quote}.oil "$lib/utf8/codec.oil" \
    "$tmp/parser.oil" "$index/links.oil" "$tmp"/{cursor,buffer}.oil \
    "$dir"/{transport,documents,navigation,main}.oil -o "$1" --target "${2:-$host}"
