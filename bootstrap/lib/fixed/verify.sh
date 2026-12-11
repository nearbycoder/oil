#!/usr/bin/env bash
# Only the tests use Python. Production code needs the self-hosted seed alone.
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
seed="../../seeds/oil-$host"
verify_program() {
    local name=$1
    shift
    local target out
    for target in "$host" "$guest"; do
        out="$d/$name-$target"
        "$seed" build "$@" -o "$out" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "$@" -o "$out-cross" --target "$target"
            cmp "$out" "$out-cross"
        fi
    done
}
verify_program arithmetic fixed.oil tests/probe.oil
python3 tests/oracle.py "$d/arithmetic-$host"
if [[ -n $emulator ]]; then
    python3 tests/oracle.py "$emulator" "$d/arithmetic-$guest"
else
    echo "Compiled $guest. Set the guest QEMU path for cross-seed and execution checks."
fi
