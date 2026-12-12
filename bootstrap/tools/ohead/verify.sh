#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
sha256sum -c SHA256SUMS
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sources=(lib/streams/bulk.oil tools/ohead/{options,stream,headers,omit,main}.oil)
"./seeds/oil-$host" check "${sources[@]}"
for target in "$host" "$other"; do
    tools/ohead/build.sh "$tmp/$target" "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "./seeds/oil-$other" build "${sources[@]}" -o "$tmp/$target.cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target.cross"
    fi
done
python3 tools/ohead/verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 tools/ohead/verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
