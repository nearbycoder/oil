#!/usr/bin/env bash
# Only the verification environment needs rg, Python, and optional QEMU.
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
sources=(lib/utf8/codec.oil lib/utf8/packed.oil
         lib/utf8/unicode/fold_data.oil lib/utf8/unicode/classify.oil lib/utf8/unicode/category.oil
         tools/ogrep/options.oil tools/ogrep/regex.oil tools/ogrep/search.oil
         tools/ogrep/decode.oil tools/ogrep/multiline.oil
         tools/ogrep/main.oil tools/ogrep/paths.oil tools/ogrep/entry.oil)
compiler=./seeds/oil-$host
strict=(--must-use --strict-borrows)
"$compiler" check --json --all "${strict[@]}" "${sources[@]}"
if [[ -n $emulator ]]; then
    "$emulator" "./seeds/oil-$other" check --json --all "${strict[@]}" "${sources[@]}"
fi
for target in "$host" "$other"; do
    "$compiler" build "${strict[@]}" "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "./seeds/oil-$other" build "${strict[@]}" "${sources[@]}" -o "$tmp/$target-from-$other" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-from-$other"
    fi
done
python3 tools/ogrep/verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 tools/ogrep/verify.py "$emulator" "$tmp/$other"
    python3 tools/ogrep/regex/verify.py --oracle
else
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
python3 tools/ogrep/paths/verify.py
