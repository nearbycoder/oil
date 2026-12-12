#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Linux x64 or ARM64 required" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
export OIL="$PWD/seeds/oil-linux-$host"
sources=(tools/oindex/{scan,declarations,buffer}.oil tools/olint/builtins.oil
         tools/oguard/{constants,flow,calls,walk,expressions,report,main}.oil)
lint=(tools/oindex/{scan,declarations,links,buffer}.oil
      tools/olint/{report,options,expressions,flow,builtins,effects,bindings,analysis,main}.oil)
"$OIL" check "${sources[@]}"
"$OIL" build "${lint[@]}" -o "$d/olint"
"$d/olint" --must-use "${sources[@]}" >/dev/null
for cpu in "$host" "$other"; do
    "$OIL" build "${sources[@]}" -o "$d/$cpu" --target "linux-$cpu"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-linux-$other" build "${sources[@]}" -o "$d/cross-$cpu" --target "linux-$cpu"
        cmp "$d/$cpu" "$d/cross-$cpu"
    fi
done
# Run --must-use from this checkout on every available host.
"$OIL" build oil.oil -o "$d/current-$host" --target "linux-$host"
if [[ -n $emulator ]]; then
    "$emulator" "seeds/oil-linux-$other" build oil.oil -o "$d/current-$other" --target "linux-$other"
fi
python3 -B tools/oguard/tests/check.py "$d" "$host" "$other" "$emulator" "${sources[@]}"

# Exercise the current compiler frontend without replacing either seed.
for file in tests/updates/pass/*.oil; do
    OIL="$d/current-$host" tools/oguard/oguard "$file" >/dev/null
done
echo "Record updates passed with a temporary compiler built from oil.oil"
