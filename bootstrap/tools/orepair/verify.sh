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
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    tools/orepair/build.sh "$tmp/$target" "$target"
    set --
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then echo "Skipping $target execution without QEMU"; continue; fi
        set -- "$emulator"
    fi
    python3 -IB tools/orepair/verify.py "$tmp/$target" "seeds/oil-$target" "$@"
done
python3 -IB tools/orepair/verify_effects.py
