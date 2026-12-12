#!/usr/bin/env bash
# Use a rebuilt compiler. The optional emulator runs the compiler itself.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Need Linux x64, Linux ARM64 or Apple silicon' >&2; exit 1 ;;
esac
compiler=( "${1:?usage: run.sh COMPILER [TARGET [COMPILER_EMULATOR]]}" )
target=${2:-$host}
if [[ -n ${3:-} ]]; then compiler=("$3" "$1"); fi
case "$target" in
    "$host") runner=(env) ;;
    linux-arm64) runner=("${QEMU_AARCH64:-${3:?set QEMU_AARCH64 for ARM64 execution}}") ;;
    linux-x64) runner=("${QEMU_X86_64:-${3:?set QEMU_X86_64 for x64 execution}}") ;;
    *) echo "Unsupported target $target" >&2; exit 1 ;;
esac

build() {
    if [[ $host == macos-arm64 ]]; then
        [[ $target == "$host" ]] || { echo "Unsupported Mac target $target" >&2; return 1; }
        "${compiler[@]}" build "$@"
    else
        "${compiler[@]}" build "$@" --target "$target"
    fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for source in "$here"/pass/*.oil; do
    exe="$tmp/${source##*/}"
    build "$source" -o "$exe"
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
    build "$here/fail/$file" -o "$tmp/invalid" 2>"$tmp/build" || status=$?
    test "$status" = 2 && test ! -e "$tmp/invalid" && cmp "$tmp/message" "$tmp/build" || {
        echo "Unexpected build result for $file on $target" >&2
        cat "$tmp/build" >&2
        exit 1
    }
done <"$here/fail/expected.tsv"
echo "Verified typed results on $target"
