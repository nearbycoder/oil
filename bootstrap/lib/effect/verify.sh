#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
compiler="../../seeds/oil-$host"
sources=(failure.oil)

verify() {
    local name=$1 target binary
    local -a run
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "$compiler" build "${sources[@]}" tests/assert.oil "tests/$name.oil" -o "$binary" --target "$target"
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Built $name for $guest. Set the guest emulator path to run it."
            continue
        fi
        "${run[@]}" </dev/null >"$d/output"
        cmp /dev/null "$d/output"
        echo "Verified effect $name on $target"
    done
}
verify failure
