#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.."
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Requires Linux x64 or ARM64" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed=bootstrap/seeds/oil-$host
bootstrap/tools/opack/build.sh "$tmp/opack" "$host"
"$seed" build bootstrap/tools/oindex/{scan,declarations,buffer}.oil \
    bootstrap/lib/json/{strings,parse,navigation,values}.oil \
    bootstrap/tools/oproject/{baseline,suite}.oil -o "$tmp/suite"
for target in "$host" "$other"; do
    # Compose from the current source, which may be ahead of the seed.
    "$seed" build bootstrap/oil.oil -o "$tmp/oil-$target" --target "$target"
    OIL_SEED="$seed" OIL_RUNNER= "$here/build.sh" "$tmp/obuild-$target" "$target"
    OIL_SEED="$tmp/oil-$host" OIL_RUNNER= "$here/build.sh" "$tmp/stage-$target" "$target"
    cmp "$tmp/obuild-$target.native" "$tmp/stage-$target.native"
    cmp "$tmp/obuild-$target.worker" "$tmp/stage-$target.worker"
    runner=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then echo "Built $target. Skipping execution without QEMU."; continue; fi
        runner=("$emulator")
    fi
    python3 -IB "$here/verify.py" "$tmp" "$target" "${runner[@]}"
done
