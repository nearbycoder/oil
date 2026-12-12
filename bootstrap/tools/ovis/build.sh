#!/usr/bin/env bash
# Bind the opack and oindex library functions in one shared Oil namespace.
set -euo pipefail
if [[ $# != 2 || -z $1 ]]; then
    echo "Usage: $0 OUTPUT linux-x64|linux-arm64" >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 1 ;;
esac
case $2 in linux-x64|linux-arm64) ;; *) echo "Unsupported target $2" >&2; exit 2 ;; esac
dir=$(dirname -- "$0")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# The upstream tools each own main, diagnostics and some same-named
# helpers. Keep graph-locked's assemble, supplying our own graph_report
# and JSON errors. Only temporary compilation inputs are adapted.
awk '
    /^fn / { omit = $2 ~ /^(main|set|inc|note|graph_[a-z_]+)\(/ }
    !omit {
        gsub(/token\(\)/, "pack_token()")
        gsub(/resolve\(\)/, "pack_resolve()")
        gsub(/bucket\(/, "pack_bucket(")
        gsub(/fail\(/, "pack_fail(")
        gsub(/stderr, stdout/, "stdout")
        gsub(/stderr/, "stdout")
        gsub(/process_exit\(2\)/, "pack_abort()")
        print
    }
' "$dir"/../opack/{manifest,order,imports,main}.oil > "$tmp/pack.oil"
# Retain the scanner, excluding its CLI file reader and error renderer.
awk '
    /^fn / { omit = $2 ~ /^(json_emit|path[_a-z]*|json_string|fail|input_error|read_input|inputs)\(/ }
    !omit
' "$dir/../oindex/scan.oil" > "$tmp/scan.oil"
awk '
    /^fn / { use = $2 ~ /^(binding|body_pairs|loop_bindings|dfs_enter|finish_order|component_add|component|index_cycles)\(/ }
    use
' "$dir"/../oindex/{query,json,rename}.oil > "$tmp/queries.oil"

compiler=( "${OIL_SEED:-$dir/../../seeds/oil-$host}" )
if [[ -n ${OIL_EMULATOR:-} ]]; then compiler=( "$OIL_EMULATOR" "${compiler[@]}" ); fi
"${compiler[@]}" build "$dir/../../lib/ascii.oil" "$dir/../../targets/macos/sha256.oil" \
    "$tmp"/{pack,scan}.oil "$dir"/../oindex/{declarations,links,buffer}.oil \
    "$tmp/queries.oil" "$dir/../olint/builtins.oil" "$dir"/{project,surface,scopes,check,main}.oil \
    -o "$1" --target "$2"
