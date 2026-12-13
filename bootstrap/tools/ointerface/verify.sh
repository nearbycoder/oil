#!/usr/bin/env bash
set -euo pipefail
lang2=0
if [[ ${1:-} == --lang2 ]]; then lang2=1; shift; fi
if (( $# > 1 )); then echo "usage: $0 [--lang2] [SEEDS_DIRECTORY]" >&2; exit 2; fi
dir=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-$dir/../../seeds}
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for target in "$host" "$other"; do
    OIL_SEED="$seeds/oil-$host" OIL_EMULATOR= "$dir/build.sh" "$tmp/$target" "$target"
    python3 -IB "$dir/../../tests/targets/check_elf.py" "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        OIL_SEED="$seeds/oil-$other" OIL_EMULATOR="$emulator" \
            "$dir/build.sh" "$tmp/cross-$target" "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
    fi
done
python3 -IB "$dir/verify.py" "$tmp" "$seeds" "$host" "$other" "$emulator" "$lang2"
