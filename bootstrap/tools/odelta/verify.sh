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
sources=(tools/oindex/{scan,declarations,links,buffer}.oil tools/olint/builtins.oil tools/odelta/main.oil)
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    if [[ $target == macos-arm64 ]]; then
        "seeds/oil-$host" build "${sources[@]}" -o "$tmp/$target"
        /usr/bin/codesign --verify --strict "$tmp/$target"
        continue
    fi
    "seeds/oil-$host" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
done
if [[ -n $emulator ]]; then
    python3 -B tools/odelta/verify.py "$tmp/$host" "$emulator" "$tmp/$other"
else
    python3 -B tools/odelta/verify.py "$tmp/$host"
    if [[ -n $other ]]; then echo "Skipped $other execution and second-seed comparison (no emulator configured)"; fi
fi
