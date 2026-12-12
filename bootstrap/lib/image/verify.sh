#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    "Linux x86_64") host=x64; guest=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; guest=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(../raster/surface.oil ../codec/common.oil ../codec/wire.oil ../codec/checksum.oil ../codec/zlib.oil
         ../inflate/inflate.oil header.oil chunks.oil passes.oil stream.oil filters.oil decode.oil encode.oil)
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
build bounds tests/bounds.oil
verify_output() {
    local arch=$1
    shift
    "$@" "$d/bounds-$arch"
    python3 -B tests/check.py "$@" "$d/probe-$arch"
}
verify_output "$host"
if [[ -n "$emulator" ]]; then
    verify_output "$guest" "$emulator"
else
    echo "Compiled linux-$guest. Set the guest QEMU path for cross-seed and execution checks."
fi
