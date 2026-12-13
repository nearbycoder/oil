#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; other=; emulator= ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
seed=seeds/oil-$host
tools/ocontext03/build.sh "$work/collect"
tools/osession/build.sh "$work/session"
"$seed" build tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
    tools/olint/builtins.oil tools/oindex/{rename,main}.oil -o "$work/index"
tools/opack/build.sh "$work/pack" "$host"
set --
if [[ -n $other ]]; then
    tools/ocontext03/build.sh "$work/other" "$other"
    python3 -IB tests/targets/check_elf.py "$host" "$work/collect"
    python3 -IB tests/targets/check_elf.py "$other" "$work/other"
    if [[ -n $emulator ]]; then
        set -- "$emulator"
    else
        echo "Skipping $other execution without QEMU"
    fi
fi
python3 -IB tools/ocontext03/verify.py "$work" "$@"
