#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
dir=tools/ounmap
sources=(targets/macos/sha256.oil tools/ofmt/{lex,groups}.oil "$dir"/{map,main}.oil)
fmt=(tools/ofmt/{io,lex,groups,layout,main}.oil)
"seeds/oil-$host" check --strict-borrows --must-use "${sources[@]}"
for target in "$host" "$other"; do
    "$dir/build.sh" "$tmp/ounmap-$target" "$target"
    "seeds/oil-$host" build "${fmt[@]}" -o "$tmp/ofmt-$target" --target "$target"
    python3 -IB tests/targets/check_elf.py "$target" "$tmp/ounmap-$target" "$tmp/ofmt-$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/cross-$target" --target "$target"
        cmp "$tmp/ounmap-$target" "$tmp/cross-$target"
    fi
done
python3 -IB "$dir/verify.py" "$tmp" "$host" "$other" "$emulator"
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and cross-seed comparison (no emulator configured)"
fi
