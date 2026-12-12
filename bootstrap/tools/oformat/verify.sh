#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for target in "$host" "$other"; do
    tools/oformat/build.sh "$tmp/$target" "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ $target == "$host" || -n $emulator ]]; then
        "seeds/oil-$host" build oil.oil -o "$tmp/$target-oil" --target "$target"
        tools/ounmap/build.sh "$tmp/$target-ounmap" "$target"
    fi
    if [[ -n $emulator ]]; then
        OIL_SEED="seeds/oil-$other" OIL_EMULATOR="$emulator" \
            tools/oformat/build.sh "$tmp/cross-$target" "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
    fi
done
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
else
    echo 'Both Linux seeds produced byte-identical adapters for each target'
fi
"seeds/oil-$host" build --must-use --strict-borrows tools/ofmt/{io,lex,groups,layout,main}.oil -o "$tmp/ofmt"
for file in tools/oformat/*.oil; do "$tmp/ofmt" --check < "$file"; done
python3 -B tools/oformat/verify.py "$tmp/ofmt" "$tmp/$host" "$emulator" "$tmp/$other"
