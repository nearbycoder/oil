#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed="seeds/oil-$host"
dir=tools/oaddr
sources=(targets/macos/{sha256,image}.oil "$dir"/{map,image,snapshot,stack,json,main}.oil)
"$seed" check --strict-borrows --must-use "${sources[@]}"
if [[ -n $emulator ]]; then
    "$emulator" "seeds/oil-$other" check --strict-borrows --must-use "${sources[@]}"
fi
for target in "$host" "$other"; do
    "$seed" build oil.oil -o "$tmp/oil-$target" --target "$target"
    "$dir/build.sh" "$tmp/oaddr-$target" "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/oil-$target" "$tmp/oaddr-$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build oil.oil -o "$tmp/seed-$target" --target "$target"
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/tool-$target" --target "$target"
        cmp "$tmp/oil-$target" "$tmp/seed-$target"
        cmp "$tmp/oaddr-$target" "$tmp/tool-$target"
    fi
done
python3 -B "$dir/verify.py" "$tmp" "$host" "$other" "$emulator"
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
