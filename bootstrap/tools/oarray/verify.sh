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
"$seed" build ../../oil.oil -o "$tmp/stage" --target "$host"
for target in "$host" "$other"; do
    tool="$tmp/oarray-$target"
    OIL_RUNNER= OIL_SEED="$seed" ./build.sh "$tool" "$target"
    OIL_RUNNER= OIL_SEED="$tmp/stage" ./build.sh "$tool.stage" "$target"
    cmp "$tool" "$tool.stage"
    python3 -IB ../../tests/targets/check_elf.py "$target" "$tool"
    if [[ -n $emulator ]]; then
        OIL_RUNNER="$emulator" OIL_SEED="../../seeds/oil-$other" ./build.sh "$tool.other" "$target"
        cmp "$tool" "$tool.other"
    fi
done
python3 -IB verify.py "$tmp" "$host" "$other" "$emulator"
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and second-seed comparisons (no emulator configured)"
fi
