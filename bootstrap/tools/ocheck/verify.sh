#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed="../../seeds/oil-$host"
for target in "$host" "$other"; do
    # ocheck embeds the compiler source, which can be ahead of the seeds.
    "$seed" build ../../oil.oil -o "$tmp/oil-$target" --target "$target"
    image="$tmp/ocheck-$target"
    OIL_SEED="$seed" OIL_RUNNER= ./build.sh "$image" "$target"
    OIL_SEED="$tmp/oil-$host" OIL_RUNNER= ./build.sh "$image.stage" "$target"
    cmp "$image" "$image.stage"
    if [[ -n $emulator ]]; then
        OIL_SEED="../../seeds/oil-$other" OIL_RUNNER="$emulator" ./build.sh "$image.cross" "$target"
        cmp "$image" "$image.cross"
        echo "Both seeds produced identical $target checkers"
    fi
    runner=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then echo "Built $target. Skipping execution without QEMU."; continue; fi
        runner=("$emulator")
    fi
    python3 -IB verify.py "$image" "$tmp/oil-$target" "${runner[@]}"
done
