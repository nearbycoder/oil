#!/usr/bin/env bash
# The generated programs depend only on their Oil source and a Linux kernel.
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    "Linux x86_64") host=x64; guest=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; guest=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(surface.oil shapes.oil paint.oil sprites.oil ppm.oil)
build() {
    local name=$1 source=$2 arch
    for arch in "$host" "$guest"; do
        local out="$d/$name-$arch"
        local args=(build "${sources[@]}" "$source")
        "../../seeds/oil-linux-$host" "${args[@]}" -o "$out" --target "linux-$arch"
        if [[ -n "$emulator" ]]; then
            "$emulator" "../../seeds/oil-linux-$guest" "${args[@]}" -o "$out-cross" --target "linux-$arch"
            cmp "$out" "$out-cross"
        fi
    done
}
build probe tests/probe.oil
build export tests/export.oil
python3 tests/oracle.py "$d/probe-$host"
python3 -B tests/export.py "$d/export-$host"
if [[ -n "$emulator" ]]; then
    python3 tests/oracle.py "$emulator" "$d/probe-$guest"
    python3 -B tests/export.py "$emulator" "$d/export-$guest"
else
    echo "Compiled linux-$guest. Set the guest QEMU path to run and compare both seeds."
fi
