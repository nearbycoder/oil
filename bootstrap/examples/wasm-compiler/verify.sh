#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-"$here/../../seeds"}
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; guest=; emulator= ;;
    *) echo 'Expected Linux x64, Linux ARM64 or Apple silicon' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
seed=$seeds/oil-$host
OIL_SEED="$seed" "$here/build.sh" "$tmp/build"
args=("$tmp/build" "$seed")
if [[ -n $emulator ]]; then
    "$emulator" "$seeds/oil-$guest" build "$here"/../../targets/wasm/{source,binary,compile}.oil -o "$tmp/build/guest"
    args+=("$emulator" "$seeds/oil-$guest")
elif [[ -n $guest ]]; then
    echo "SKIP $guest execution (no emulator configured)"
fi
node "$here/verify.mjs" "${args[@]}"
