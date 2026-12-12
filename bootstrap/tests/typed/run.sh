#!/usr/bin/env bash
# Use a rebuilt compiler. The optional emulator runs the compiler itself.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
compiler=( "${1:?usage: run.sh COMPILER [TARGET [COMPILER_EMULATOR]]}" )
target=${2:-$host}
if [[ -n ${3:-} ]]; then compiler=("$3" "$1"); fi
case "$target" in
    "$host") runner=() ;;
    linux-arm64) runner=("${QEMU_AARCH64:-${3:?set QEMU_AARCH64 for ARM64 execution}}") ;;
    linux-x64) runner=("${QEMU_X86_64:-${3:?set QEMU_X86_64 for x64 execution}}") ;;
    *) echo "Unsupported target $target" >&2; exit 1 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for source in "$here"/pass/*.oil; do
    exe="$tmp/${source##*/}"
    "${compiler[@]}" build "$source" -o "$exe" --target "$target"
    "${runner[@]}" "$exe" >"$tmp/actual" 2>"$tmp/errors"
    test ! -s "$tmp/errors"
    cmp "${source%.oil}.out" "$tmp/actual"
done

test -s "$here/fail/expected.tsv"
while IFS=$'\t' read -r file message || [[ -n $file ]]; do
    status=0
    "${compiler[@]}" check "$here/fail/$file" 2>"$tmp/message" || status=$?
    if [[ $status != 2 || -z $message ]] || ! grep -Fq -- "$message" "$tmp/message"; then
        echo "Expected $file to fail with '$message', got status $status" >&2
        cat "$tmp/message" >&2
        exit 1
    fi
    status=0
    "${compiler[@]}" build "$here/fail/$file" -o "$tmp/invalid" --target "$target" 2>"$tmp/build" || status=$?
    test "$status" = 2 && test ! -e "$tmp/invalid" && cmp "$tmp/message" "$tmp/build" || {
        echo "Unexpected build result for $file on $target" >&2
        cat "$tmp/build" >&2
        exit 1
    }
done <"$here/fail/expected.tsv"
echo "Verified typed results on $target"
