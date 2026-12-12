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
fmt="$dir/../ofmt"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

# Share ofmt's workspace, layout sink, option helpers and buffered JSON writer.
# The adapter supplies usage(), input, error envelope, gap checks and range encoding.
awk '/^fn / { keep = $2 ~ /^(limit|input_base|output_base|set|add_to|reserve|copy|flush_edits|edit_byte|edit_text|edit_offset|output_byte|invalid_options|read_width)\(/ }
     keep' "$fmt"/{io,main}.oil > "$tmp/shared.oil"

compiler=( "${OIL_SEED:-$dir/../../seeds/oil-$host}" )
if [[ -n ${OIL_EMULATOR:-} ]]; then compiler=( "$OIL_EMULATOR" "${compiler[@]}" ); fi
"${compiler[@]}" build --must-use --strict-borrows "$dir/../../lib/json/"{strings,parse,navigation}.oil \
    "$dir/../../targets/macos/sha256.oil" "$tmp/shared.oil" "$fmt"/{lex,groups,layout}.oil \
    "$dir"/{request,edits,main}.oil -o "$1" --target "${2:-$host}"
