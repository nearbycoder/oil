#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for target in "$host" "$other"; do
    ./build.sh "$tmp/$target" "$target"
    python3 ../../tests/targets/check_elf.py "$target" "$tmp/$target"
done
export LC_ALL=C
python3 verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped $other execution (no emulator configured)"
fi
