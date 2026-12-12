#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
../../seeds/oil-"$host" check main.oil
for target in "$host" "$other"; do
    ./build.sh "$tmp/$target" "$target"
    python3 ../../tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" ../../seeds/oil-"$other" build main.oil -o "$tmp/rebuilt" --target "$target"
        cmp "$tmp/rebuilt" "$tmp/$target"
        rm "$tmp/rebuilt"
    fi
done
python3 verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
