#!/usr/bin/env bash
# Build a freestanding command. Select Oil library functions from the
# existing tools in a temporary directory, leaving their CLIs unchanged.
set -euo pipefail
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 2 ;;
esac
if (( $# < 1 || $# > 2 )); then
    echo "usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
target=${2:-$host}
case "$target" in linux-x64|linux-arm64) ;; *) echo "Unsupported target $target" >&2; exit 2 ;; esac
dir=$(cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Keep oindex's scanner, parser and reference tables, substituting only
# this command's input, diagnostic and package visibility rules.
awk '
    /^fn / { omit = $2 ~ /^(inputs|fail|path|path_tail|path_width|json_emit|json_string|visible_from|declarations_conflict)\(/ }
    !omit
' "$dir"/../oindex/{scan,declarations,links}.oil > "$tmp/index.oil"
awk '
    /^fn / { use = $2 ~ /^(contract_token|contract_less|sort_contract)\(/ }
    use
' "$dir/../odoc/render.oil" > "$tmp/sort.oil"
awk '/^fn / { omit = $2 ~ /^public_needs\(/ } !omit' \
    "$dir/../ovis/surface.oil" > "$tmp/surface.oil"
sources=("$tmp"/{index,sort,surface}.oil "$dir/../olint/builtins.oil"
         "$dir"/{interface,main}.oil)
compiler=("${OIL_SEED:-$dir/../../seeds/oil-$host}")
if [[ -n ${OIL_EMULATOR:-} ]]; then compiler=("$OIL_EMULATOR" "${compiler[@]}"); fi
flags=(--must-use --strict-borrows)
"${compiler[@]}" check --json --all "${flags[@]}" "${sources[@]}"
"${compiler[@]}" build "${flags[@]}" "${sources[@]}" -o "$1" --target "$target"
