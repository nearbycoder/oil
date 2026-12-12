#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
boot=$(cd -- "$here/../.." && pwd)
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--must-use --strict-borrows)
source_file="$here/main.oil"

verify_output() {
    local label=$1
    shift
    "$@" </dev/null > "$tmp/$label.out" 2> "$tmp/$label.err" || {
        cat "$tmp/$label.err" >&2
        return 1
    }
    diff -u /dev/null "$tmp/$label.err"
    diff -u "$here/expected.txt" "$tmp/$label.out"
    echo "Verified $label output"
}

verify_linux() {
    local cpu=$1 target
    shift
    local compiler=("$@" "$boot/seeds/oil-$cpu")
    "${compiler[@]}" check --json --all "${strict[@]}" "$source_file"
    for target in "$host" "$guest"; do
        "${compiler[@]}" build "${strict[@]}" "$source_file" -o "$tmp/$cpu-$target" --target "$target"
        if [[ $cpu == "$guest" ]]; then cmp "$tmp/$host-$target" "$tmp/$guest-$target"; fi
    done
    verify_output "$cpu" "$@" "$tmp/$cpu-$cpu"
}

verify_linux "$host"
if [[ -n $emulator ]]; then
    verify_linux "$guest" "$emulator"
    echo 'Both Linux seeds produced identical images per target'
else
    echo "Built $guest only (no emulator configured)"
fi

build_generator() {
    local name=$1
    shift
    "$boot/seeds/oil-$host" check "${strict[@]}" "$@"
    "$boot/seeds/oil-$host" build "${strict[@]}" "$@" -o "$tmp/$name"
}

build_generator wasm "$boot"/targets/wasm/{source,binary,compile}.oil
"$tmp/wasm" "$source_file" -o "$tmp/standalone.wasm"
"$tmp/wasm" --runtime "$source_file" -o "$tmp/runtime.wasm"
for mode in standalone runtime; do
    verify_output "wasm-$mode" node "$boot/tests/portable/run.mjs" "$tmp/$mode.wasm"
done

build_generator pe "$boot"/targets/windows/{source,expressions,statements,pe,x64,main}.oil
"$tmp/pe" check --json "$source_file"
"$tmp/pe" build "$source_file" -o "$tmp/board.exe"
"$boot/targets/macos/rebuild.sh" "$tmp/mac"
"$tmp/mac/oil-cross" check --json --all "${strict[@]}" "$source_file"
"$tmp/mac/oil-cross" build "${strict[@]}" "$source_file" -o "$tmp/board-mac"
[[ -s "$tmp/board.exe" && -s "$tmp/board-mac" ]]
echo 'Cross-built Windows x64 and macOS ARM64 (build only)'
