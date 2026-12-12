#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
./build.sh "$d/host" "$host"
./build.sh "$d/guest" "$guest"
python3 check.py "$d/host"
echo "Verified stream-crc on $host"
if [[ -n $emulator ]]; then
    python3 check.py "$emulator" "$d/guest"
    echo "Verified stream-crc on $guest"
else
    echo "Built stream-crc for $guest. Set the guest emulator path to run it."
fi
