#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
sha256sum -c SHA256SUMS
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sources=(lib/time/calendar.oil lib/time/arithmetic.oil lib/time/parse.oil
         lib/utf8/codec.oil lib/utf8/unicode/fold_data.oil lib/utf8/unicode/classify.oil
         tools/ofd/options.oil tools/ofd/filter.oil tools/ofd/walk.oil tools/ofd/main.oil)
compiler=./seeds/oil-$host
"$compiler" check "${sources[@]}"
for target in "$host" "$other"; do
    "$compiler" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "./seeds/oil-$other" build "${sources[@]}" -o "$tmp/$target-from-$other" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-from-$other"
    fi
done
args=("$tmp/$host")
if [[ -n $emulator ]]; then
    args+=("$emulator" "$tmp/$other")
fi
python3 tools/ofd/verify.py "${args[@]}"
