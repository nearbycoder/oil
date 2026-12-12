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
sources=(tools/oindex/{scan,declarations,links,query,buffer,json}.oil tools/olint/builtins.oil tools/oindex/{rename,main}.oil)
for target in "$host" "$other"; do
    ./seeds/oil-"$host" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" ./seeds/oil-"$other" build "${sources[@]}" -o "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
done
python3 tools/oindex/verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 tools/oindex/verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped execution on $other and second-seed comparison (no emulator configured)"
fi
python3 tools/oindex/rename.py "$tmp/$host" "./seeds/oil-$host" "$emulator" "$tmp/$other" "./seeds/oil-$other"
python3 tools/oindex/corpus.py "./seeds/oil-$host" "$tmp/$host" "$emulator" "$tmp/$other" "${sources[@]}"
