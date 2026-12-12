#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sources=(
    tools/oindex/{scan,declarations,links,buffer}.oil
    tools/olint/builtins.oil
    tools/oloan/{scopes,views,report,writes,capture,analysis,main}.oil
)
seed="seeds/oil-$host"
compiler="$tmp/oil-$host"
"$seed" build oil.oil -o "$compiler" --target "$host"
if [[ -n "$emulator" ]]; then
    "$emulator" "seeds/oil-$other" build oil.oil -o "$tmp/oil-$other" --target "$other"
fi
"$compiler" check --must-use --strict-borrows "${sources[@]}"
for target in "$host" "$other"; do
    "$seed" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    "$compiler" build "${sources[@]}" -o "$tmp/stage-$target" --target "$target"
    cmp "$tmp/$target" "$tmp/stage-$target"
    python3 -IB tests/targets/check_elf.py "$target" "$tmp/$target"
    "$compiler" build tools/oloan/examples/alias.oil -o "$tmp/demo-$target" --target "$target"
    if [[ -n "$emulator" ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/cross-$target" --target "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
    fi
done
python3 -IB tools/oloan/verify.py "$tmp" "$host" "$other" "$emulator" "${sources[@]}"
python3 -IB tools/oloan/helper_intervals.py "$tmp" "$host" "$other" "$emulator"
