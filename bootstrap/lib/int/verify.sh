#!/usr/bin/env bash
# The Oil programs need only a bootstrap seed. Python supplies test oracles.
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac

(cd ../.. && sha256sum -c SHA256SUMS)
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

build_program() {
    local name=$1 target image
    shift
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "../../seeds/oil-$host" build core.oil "$@" -o "$image" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build core.oil "$@" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
        fi
    done
}

build_program example arithmetic.oil division.oil bits.oil decimal.oil endian.oil example.oil
build_program cast_bounds tests/cast_bounds.oil
build_program numeric arithmetic.oil division.oil tests/probe.oil tests/numeric_probe.oil
build_program bits bits.oil tests/probe.oil tests/bits_probe.oil
build_program io decimal.oil endian.oil tests/io_probe.oil

verify_target() {
    local target=$1 suite
    shift
    echo "Checking signed integers on $target"
    "$@" "$d/example-$target" >"$d/output"
    cmp example.expected "$d/output"
    "$@" "$d/cast_bounds-$target"
    for suite in numeric bits io; do
        python3 -B "tests/test_$suite.py" "$@" "$d/$suite-$target"
    done
}

verify_target "$host"
if [[ -n $emulator ]]; then
    verify_target "$guest" "$emulator"
    echo 'Both seeds produced identical executables for each target.'
else
    echo "Built $guest. Set the guest QEMU path to compare seeds and run the guest tests."
fi
