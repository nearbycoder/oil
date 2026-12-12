#!/usr/bin/env bash
# Build the single-file checker and array pass into one freestanding tool.
set -euo pipefail
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 2 ;;
esac
if (( $# < 1 || $# > 2 )); then
    echo "usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
dir=$(cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
compiler=${OIL_SEED:-$dir/../../seeds/oil-$host}
runner=()
if [[ -n ${OIL_RUNNER:-} ]]; then runner=( "$OIL_RUNNER" ); fi
"${runner[@]}" "$compiler" build "$dir/../ocheck/prepare.oil" -o "$tmp/prepare"
# Give parser entry points and the error reporter private names in
# this temporary copy. The final check dispatches to the original parser.
"${runner[@]}" "$tmp/prepare" < "$dir/../../oil.oil" |
    "${runner[@]}" "$tmp/prepare" 'fn stop(' 'fn find_constant(' 'fn bind(' \
        'fn typename(' 'fn plain_payload(' \
        'fn payload_annotation(' 'fn nominal_declaration(' 'fn special_call(' 'fn tagged_constructor(' \
        'fn infix(' 'fn argument(' 'fn read_name(' 'fn prefix(' 'fn comparison_guard(' > "$tmp/check.oil"
"${runner[@]}" "$compiler" build "$tmp/check.oil" "$dir"/../ocheck/{single,oneshot}.oil \
    "$dir"/{arrays,emit,main}.oil -o "$1" --target "${2:-$host}"
