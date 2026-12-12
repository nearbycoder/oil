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
sources=(../raster/surface.oil ../raster/shapes.oil ../raster/paint.oil ../raster/sprites.oil
         ../codec/common.oil ../codec/wire.oil ../codec/checksum.oil ../codec/zlib.oil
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
(
    sources=(../raster/surface.oil ../codec/common.oil ../codec/wire.oil qoi.oil qoi_encode.oil)
    build qoi tests/qoi.oil
)
(
    sources+=(qoi.oil asset.oil)
    build region tests/region.oil
    sources+=(qoi_encode.oil indexed.oil)
    build convert examples/convert.oil
)
(
    sources+=(indexed.oil)
    build probe tests/probe.oil
)
build bounds tests/bounds.oil
build roundtrip tests/roundtrip.oil
build courier examples/courier.oil
build sheet examples/sheet.oil
verify_output() {
    local arch=$1
    shift
    python3 -B tests/qoi.py "$@" "$d/qoi-$arch"
    python3 -B tests/region.py "$@" "$d/region-$arch"
    "$@" "$d/bounds-$arch"
    "$@" "$d/roundtrip-$arch" >"$d/stats-$arch"
    printf "524652\n1518087960\n" | cmp - "$d/stats-$arch"
    "$@" "$d/courier-$arch" >"$d/courier-$arch.png"
    echo "8b01a6cd413a1aa4e0eaf646881319b299591e9bf82b121e993566804b372815  $d/courier-$arch.png" | sha256sum -c -
    "$@" "$d/probe-$arch" decode <"$d/courier-$arch.png" >"$d/pixels-$arch"
    "$@" "$d/sheet-$arch" <"$d/courier-$arch.png" >"$d/sheet-$arch.png"
    python3 -B tests/convert.py "$@" "$d/convert-$arch" "$d/probe-$arch" "$d/courier-$arch.png"
    python3 -B tests/sheet.py "$d/courier-$arch.png" "$d/sheet-$arch.png"
    test "$(wc -c <"$d/pixels-$arch")" = 3072
    python3 -B tests/indexed.py "$@" "$d/probe-$arch"
    python3 -B tests/check.py "$@" "$d/probe-$arch"
    if [[ -n ${PNG_MAGICK:-} ]]; then
        python3 -B tests/interop.py "$PNG_MAGICK" "$@" "$d/probe-$arch"
    fi
}
verify_output "$host"
if [[ -n "$emulator" ]]; then
    verify_output "$guest" "$emulator"
    cmp "$d/courier-$host.png" "$d/courier-$guest.png"
    cmp "$d/sheet-$host.png" "$d/sheet-$guest.png"
else
    echo "Compiled linux-$guest. Set the guest QEMU path for cross-seed and execution checks."
fi
