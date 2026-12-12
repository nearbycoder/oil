#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
root=$(cd -- "$here/../.." && pwd -P)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
if (( $# > 1 )); then echo "Usage: $0 [NEW_DIRECTORY]" >&2; exit 2; fi
if (( $# )); then
    parent=$(cd -- "$(dirname -- "$1")" && pwd -P)
    case "$parent/" in
        "$here/original/"*) echo 'Choose a directory outside original/' >&2; exit 2 ;;
    esac
    mkdir -- "$1"
    work=$(cd -- "$1" && pwd -P)
else
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
fi

verify() {
    local target=$1
    shift
    local out="$work/$target" seed="$root/seeds/oil-$target"
    mkdir "$out"
    "$@" "$seed" build "$root"/tools/ofmt/{io,lex,groups,layout,main}.oil \
        -o "$out/ofmt" --target "$target"
    "$@" "$seed" build "$root"/targets/macos/sha256.oil "$root"/tools/ofmt/{lex,groups}.oil \
        "$root"/tools/ounmap/{map,main}.oil -o "$out/ounmap" --target "$target"
    python3 -IB "$here/localize.py" "$out" "$seed" "$@"
    diff -u "$here/expected.json" "$out/reports/evidence.json"
    diff -r "$here/original" "$out/original"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for path in compact maps reports; do
        diff -r "$work/$host/$path" "$work/$guest/$path"
    done
    echo "Matched $host and $guest compact sources, maps and diagnostics" >&2
else
    echo "Verified $host only (no emulator configured for $guest)" >&2
fi
cat "$work/$host/reports/evidence.json"
