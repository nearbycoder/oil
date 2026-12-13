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
tmp=$(cd -- "$tmp" && pwd -P)
tools/osession/build.sh "$tmp/session"
set --
if [[ -n $other ]]; then
    tools/otransaction/build.sh "$tmp/facts" "$other"
    python3 -IB tests/targets/check_elf.py "$other" "$tmp/facts"
    if [[ -n $emulator ]]; then
        set -- "$emulator" "$tmp/facts" "$other"
    else
        echo "Skipping $other execution without QEMU"
    fi
fi
python3 -IB tools/otransaction/verify.py "$tmp" "$host" "$@"
