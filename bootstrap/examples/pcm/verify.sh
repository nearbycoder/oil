#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-"$here/../../seeds"}
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
compiler="$seeds/oil-$host"
strict=(--strict-borrows --must-use)

reject() {
    local status=0
    printf '%s\n' "$1" >"$tmp/unsafe.oil"
    "$compiler" build "${strict[@]}" "$here/boundaries.oil" "$tmp/unsafe.oil" \
        -o "$tmp/unsafe" --target "$target" 2>"$tmp/error" || status=$?
    if [[ $status != 2 || -e $tmp/unsafe ]] || ! grep -Fq "$2" "$tmp/error"; then
        echo "Expected '$2' for $1 on $target" >&2
        cat "$tmp/error" >&2
        exit 1
    fi
}

for target in "$host" "$guest"; do
    for program in main boundaries; do
        build=(build "${strict[@]}" "$here/$program.oil")
        "$compiler" "${build[@]}" -o "$tmp/$program-$target" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "$seeds/oil-$guest" "${build[@]}" -o "$tmp/$program-$target.cross" --target "$target"
            cmp "$tmp/$program-$target" "$tmp/$program-$target.cross"
        fi
    done
    reject 'fn low_only(x: i32) -> i16 { if x < -32768 { -32768 } else { x } }' 'return outside declared range'
    reject 'fn high_only(x: i32) -> i16 { if x > 32767 { 32767 } else { x } }' 'return outside declared range'
    reject 'fn narrow(x: i16, g: i8) -> i16 { x * g }' 'return outside declared range'
    reject 'fn too_loud() -> Gains { Gains(128, 0) }' 'field outside declared range'
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest QEMU path to run it and compare seeds."
            continue
        fi
        runner=("$emulator")
    fi
    "${runner[@]}" "$tmp/boundaries-$target"
    python3 -IB "$here/signals.py" "${runner[@]}" "$tmp/main-$target"
    echo "Verified PCM clipping, signals and streaming on $target"
done
