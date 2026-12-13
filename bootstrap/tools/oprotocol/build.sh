#!/usr/bin/env bash
set -euo pipefail
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
dir=$(cd -- "$(dirname -- "$0")" && pwd)
output=${1:?usage: build.sh OUTPUT [TARGET]}
target=${2:-$host}
case $target in linux-x64|linux-arm64) ;; *) echo "Unsupported target $target" >&2; exit 2 ;; esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Retain the indexer's scanner and declaration helpers, substituting a
# stderr diagnostic for its JSON renderer. Only source goes to stdout.
awk '/^fn / { omit = $2 ~ /^(json_emit|path[_a-z]*|json_string|fail)\(/ } !omit' \
    "$dir/../oindex/scan.oil" > "$tmp/scan.oil"
compiler=( "${OIL_SEED:-$dir/../../seeds/oil-$host}" )
if [[ -n ${OIL_EMULATOR:-} ]]; then compiler=( "$OIL_EMULATOR" "${compiler[@]}" ); fi
"${compiler[@]}" build --must-use --strict-borrows "$tmp/scan.oil" "$dir/../oindex/declarations.oil" \
    "$dir/../olint/builtins.oil" "$dir"/{parse,resolve,specialize,lower}.oil -o "$output" --target "$target"
