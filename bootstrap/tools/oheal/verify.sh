#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; other=; emulator= ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
inputs=(lib/json/{strings,parse,navigation,values}.oil tools/oheal/gate.oil)
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    build=(build "${inputs[@]}" -o "$tmp/$target")
    if [[ $target != macos-arm64 ]]; then build+=(--target "$target"); fi
    "seeds/oil-$host" "${build[@]}"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${inputs[@]}" -o "$tmp/cross" --target "$target"
        cmp "$tmp/$target" "$tmp/cross"
        rm "$tmp/cross"
    fi
done
python3 -IB tools/oheal/verify.py "$host"
if [[ -n $emulator ]]; then
    python3 -IB tools/oheal/verify.py "$other" "$emulator"
elif [[ -n $other ]]; then
    echo "Skipping $other execution without QEMU"
fi
