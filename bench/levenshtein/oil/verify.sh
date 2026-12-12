#!/usr/bin/env bash
# Pass the pinned upstream levenshtein directory to check both full corpora.
set -euo pipefail
if (( $# > 1 )); then
    echo "usage: $0 [upstream-levenshtein-directory]" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected Linux x64 or ARM64" >&2; exit 1 ;;
esac
seeds="$here/../../../bootstrap/seeds"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Reuse the exact functions used in measurements, replacing only the entry point.
sed '/^fn main()/,$d' "$here/main.oil" > "$tmp/functions.oil"
build() {
    local name=$1
    shift
    "$seeds/oil-$host" build "$@" -o "$name" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$seeds/oil-$guest" build "$@" -o "$name.cross" --target "$target"
        cmp "$name" "$name.cross"
    fi
}
for target in "$host" "$guest"; do
    build "$tmp/$target" "$here/main.oil"
    build "$tmp/$target.pairs" "$tmp/functions.oil" "$here/pairs.oil"
done
python3 -I "$here/oracle.py" "${1:--}" "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 -I "$here/oracle.py" "${1:--}" "$emulator" "$tmp/$guest"
else
    echo "Compiled $guest. Set the guest QEMU path for cross-seed and execution checks."
fi
