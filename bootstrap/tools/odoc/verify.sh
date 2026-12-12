#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
  "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
  "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
  *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sources=(lib/utf8/{codec,packed}.oil tools/oindex/{scan,declarations,links,query,buffer,json}.oil
         tools/odoc/{search,options,comments,render,markdown,versions,diff,main}.oil)
for target in "$host" "$other"; do
    ./seeds/oil-"$host" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" ./seeds/oil-"$other" build "${sources[@]}" -o "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
done
python3 tools/odoc/verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 tools/odoc/verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped execution on $other and second-seed comparison (no emulator configured)"
fi
python3 -IB tools/odoc/option_arrays.py "$tmp/$host" "$emulator" "$tmp/$other"
python3 tools/odoc/corpus.py "./seeds/oil-$host" "$tmp/$host" "$emulator" "$tmp/$other" "$tmp" \
    "./seeds/oil-$other" "${sources[@]}"
