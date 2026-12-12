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
sources=(surface.oil shapes.oil paint.oil sprites.oil layers.oil smooth.oil sampling.oil ppm.oil)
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
build limits tests/limits.oil
build batch tests/batch.oil
build export tests/export.oil
build dusk dusk.oil
build solstice solstice.oil
verify_output() {
    local arch=$1
    shift
    python3 tests/oracle.py "$@" "$d/probe-$arch"
    "$@" "$d/limits-$arch"
    "$@" "$d/batch-$arch" >"$d/batch-$arch.txt"
    printf "2650402\n18034256322670006863\n" | cmp - "$d/batch-$arch.txt"
    python3 -B tests/export.py "$@" "$d/export-$arch"
    "$@" "$d/dusk-$arch" >"$d/dusk-$arch.ppm"
    echo "a22fda9811c7a135fd323eb6e39a64ac82ae13cbd43191580b5e2e95282d6e13  $d/dusk-$arch.ppm" | sha256sum -c -
    "$@" "$d/solstice-$arch" >"$d/solstice-$arch.ppm"
    echo "b665dc5d152bca6f7d765a757a29906e8ce48aacfa6c05e9f1f15d81ab1473ba  $d/solstice-$arch.ppm" | sha256sum -c -
}
verify_output "$host"
if [[ -n "$emulator" ]]; then
    verify_output "$guest" "$emulator"
    cmp "$d/dusk-$host.ppm" "$d/dusk-$guest.ppm"
    cmp "$d/solstice-$host.ppm" "$d/solstice-$guest.ppm"
else
    echo "Compiled linux-$guest. Set the guest QEMU path to run and compare both seeds."
fi
