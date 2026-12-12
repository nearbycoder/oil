#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
tool=tools/oresource
sources=("$tool/model.oil" tools/oindex/{scan,declarations,links,buffer}.oil
         "$tool/"{values,report,calls,walk,main}.oil)
libs=(lib/arena/{arena,buffer,io}.oil lib/owned/{table,owner,vector,scope}.oil lib/regions/regions.oil)
seed="seeds/oil-$host"
"$seed" build oil.oil -o "$tmp/oil" --target "$host"
"$tmp/oil" check "${sources[@]}"
if [[ -n "$emulator" ]]; then
    "$emulator" "seeds/oil-$other" build oil.oil -o "$tmp/guest" --target "$other"
    "$seed" build oil.oil -o "$tmp/guest-cross" --target "$other"
    cmp "$tmp/guest" "$tmp/guest-cross"
fi
for target in "$host" "$other"; do
    OIL_SEED="$seed" "$tool/build.sh" "$tmp/$target" "$target"
    "$tmp/oil" build "${sources[@]}" -o "$tmp/stage-$target" --target "$target"
    cmp "$tmp/$target" "$tmp/stage-$target"
    python3 -IB tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n "$emulator" ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/seed-$target" --target "$target"
        cmp "$tmp/$target" "$tmp/seed-$target"
        "$emulator" "$tmp/guest" build "${sources[@]}" -o "$tmp/guest-$target" --target "$target"
        cmp "$tmp/$target" "$tmp/guest-$target"
    fi
    for sample in stale fresh unknown; do
        "$tmp/oil" build "${libs[@]}" "$tool/examples/$sample.oil" -o "$tmp/$sample-$target" --target "$target"
    done
done
python3 -IB "$tool/verify.py" "$tmp" "$host" "$other" "$emulator" "${libs[@]}"
