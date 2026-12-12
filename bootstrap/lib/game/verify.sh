#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
verify_program() {
    local name=$1 target binary
    shift
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "../../seeds/oil-$host" build "$@" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "$@" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            python3 tests/oracle.py "$name" "$binary"
        elif [[ -n $emulator ]]; then
            python3 tests/oracle.py "$name" "$emulator" "$binary"
        else
            echo "Built $name for $guest. Set the guest emulator path for execution checks."
            continue
        fi
        echo "Verified $name on $target"
    done
}
verify_program clock clock.oil tests/common.oil tests/clock.oil
verify_program random random.oil tests/common.oil tests/random.oil
verify_program input input.oil tests/common.oil tests/input.oil
verify_program sweep sweep.oil tests/common.oil tests/sweep.oil
verify_program nav nav.oil tests/common.oil tests/nav.oil
verify_program replay replay.oil tests/common.oil tests/replay.oil
verify_program ferry clock.oil input.oil nav.oil random.oil replay.oil sweep.oil example.oil
