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
dir=tools/owc
sources=(lib/streams/bulk.oil "$dir/main.oil")
sed 's@"/proc/self/fd/0"@"/proc/self/fd/oil-missing"@g' "$dir/main.oil" > "$tmp/no-proc.oil"
if cmp -s "$dir/main.oil" "$tmp/no-proc.oil"; then
    echo "The descriptor test did not disable procfs" >&2
    exit 1
fi
strict=(--must-use --strict-borrows)
"seeds/oil-$host" check --json --all "${strict[@]}" "${sources[@]}"
if [[ -n $emulator ]]; then
    "$emulator" "seeds/oil-$other" check --json --all "${strict[@]}" "${sources[@]}"
fi
for target in "$host" "$other"; do
    "$dir/build.sh" "$tmp/$target" "$target"
    "seeds/oil-$host" build "${strict[@]}" "${sources[0]}" "$tmp/no-proc.oil" -o "$tmp/no-proc-$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${strict[@]}" "${sources[@]}" -o "$tmp/second-$target" --target "$target"
        cmp "$tmp/$target" "$tmp/second-$target"
    fi
done
python3 "$dir/verify.py" "$tmp/$host"
python3 "$dir/descriptor.py" "$tmp/no-proc-$host"
if [[ -n $emulator ]]; then
    python3 "$dir/verify.py" "$emulator" "$tmp/$other"
    python3 "$dir/descriptor.py" "$(command -v "$emulator")" "$tmp/no-proc-$other"
else
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
