#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed="../../seeds/oil-$host"
# The checked-in seeds can build the lowerer but may predate array_get.
for target in "$host" "$other"; do
    compiler="$tmp/oil-$target"
    "$seed" build ../../oil.oil -o "$compiler" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "../../seeds/oil-$other" build ../../oil.oil -o "$compiler.other" --target "$target"
        cmp "$compiler" "$compiler.other"
    fi
done
for target in "$host" "$other"; do
    compiler="$tmp/oil-$target"
    "$tmp/oil-$host" build ../../oil.oil -o "$compiler.rebuilt" --target "$target"
    cmp "$compiler" "$compiler.rebuilt"
    tool="$tmp/oarray-$target"
    OIL_RUNNER= OIL_SEED="$seed" ./build.sh "$tool" "$target"
    OIL_RUNNER= OIL_SEED="$tmp/oil-$host" ./build.sh "$tool.stage" "$target"
    cmp "$tool" "$tool.stage"
    python3 -IB ../../tests/targets/check_elf.py "$target" "$compiler" "$tool"
    if [[ -n $emulator ]]; then
        "$emulator" "$tmp/oil-$other" build ../../oil.oil -o "$compiler.rebuilt-other" --target "$target"
        cmp "$compiler" "$compiler.rebuilt-other"
        OIL_RUNNER="$emulator" OIL_SEED="../../seeds/oil-$other" ./build.sh "$tool.other" "$target"
        cmp "$tool" "$tool.other"
    fi
done
python3 -IB verify.py "$tmp" "$host" "$other" "$emulator"
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and second-seed comparisons (no emulator configured)"
fi
