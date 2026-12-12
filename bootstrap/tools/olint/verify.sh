#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Linux x64 or ARM64 required" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(tools/oindex/{scan,declarations,links,buffer}.oil tools/olint/{report,options,expressions,flow,builtins,effects,bindings,analysis,main}.oil)
python3 -B tools/olint/tests/catalogue.py
python3 -B tools/olint/tests/test_catalogue.py
"seeds/oil-linux-$host" build oil.oil -o "$d/compiler"
if [[ -n "$emulator" ]]; then
    "seeds/oil-linux-$host" build oil.oil -o "$d/cross-compiler" --target "linux-$other"
fi
"$d/compiler" check "${sources[@]}"
for cpu in "$host" "$other"; do
    "$d/compiler" build "${sources[@]}" -o "$d/$cpu" --target "linux-$cpu"
    if readelf -l "$d/$cpu" | grep -Eq 'INTERP|DYNAMIC|RWE'; then
        echo "olint executable has an unexpected segment" >&2
        exit 1
    fi
    if [[ -n "$emulator" ]]; then
        "$emulator" "$d/cross-compiler" build "${sources[@]}" -o "$d/cross-$cpu" --target "linux-$cpu"
        cmp "$d/cross-$cpu" "$d/$cpu"
    fi
done
python3 -B tools/olint/tests/check.py "$d" "$d/$host" "$emulator" "$d/$other"
python3 -B tools/olint/tests/builtins.py "$d" "$d/$host" "$emulator" "$d/$other"
python3 -B tools/olint/tests/limits.py "$d" "$d/$host" "$emulator" "$d/$other"
python3 -B tools/olint/tests/corpus.py "$d/compiler" "$d/$host" "$emulator" "$d/$other" "${sources[@]}"
