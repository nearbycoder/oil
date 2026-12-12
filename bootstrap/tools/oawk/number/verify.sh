#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../../.."
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; runner=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; runner=${QEMU_X86_64:-} ;;
    *) echo "Need Linux x64 or ARM64" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
tests=tools/oawk/number
seed="./seeds/oil-linux-$host"
flags=(--must-use --strict-borrows)
python3 "$tests/test.py" "$d"
cp "$tests/format_bench.oil" "$d/format_bench.oil"
echo 58888885 >"$d/format_bench.expected"
cp "$tests/parse_bench.oil" "$d/parse_bench.oil"
echo 11431138452847993 >"$d/parse_bench.expected"
for source in "$d"/*.oil; do
    path=${source%.oil}
    for cpu in "$host" "$other"; do
        "$seed" build "${flags[@]}" tools/oawk/number.oil "$source" -o "$path-$cpu" --target "linux-$cpu"
    done
    "$path-$host" >"$path.out"
    cmp "$path.expected" "$path.out"
    if [[ -n "$runner" ]]; then
        "$runner" "./seeds/oil-linux-$other" build "${flags[@]}" tools/oawk/number.oil "$source" -o "$path-cross"
        cmp "$path-cross" "$path-$other"
        "$runner" "$path-cross" >"$path.out"
        cmp "$path.expected" "$path.out"
    fi
done
echo "Verified freestanding AWK numbers on $host${runner:+ and $other}"
