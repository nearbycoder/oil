#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tools/opack/build.sh "$work/pack" "$host"
tools/oaddr/build.sh "$work/$host" "$host"
if [[ -n $emulator ]]; then
    tools/oaddr/build.sh "$work/$other" "$other"
fi
python3 -IB tools/oprojls/verify.py "$work" "$host" "$other" "$emulator"
if command -v gdb >/dev/null; then
    python3 -IB tools/oprojls/verify_debug.py "$work" "$host"
elif [[ ${OIL_REQUIRE_GDB:-0} == 1 ]]; then
    echo "GDB required for live Oil debugging" >&2
    exit 1
else
    echo "GDB unavailable, skipping live debugger checks"
fi
